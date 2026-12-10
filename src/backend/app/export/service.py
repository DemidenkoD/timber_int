"""Deterministic case-history and C3 evaluation read model (ADR-0013 §5-§7).

Everything here is derived from stored rows with an explicit ``now``; the
module never reads the wall clock and never invents a value (C-16, C-09):

* ``conversion_bucket`` maps **every** ``OpportunityStatus`` to exactly one of
  seven buckets, so no case is missing from the denominator and none is
  counted twice.
* ``lead_time_hours`` is ``(closed_at - earliest TRIGGER fetched_at) / 3600``,
  rounded half-up to 2 dp.  It is null with an explicit ``lead_time_basis``
  while the case is not terminal (``NOT_TERMINAL``), when a terminal case has
  no ``TRIGGER`` link (``NO_TRIGGER_ALERT``), and — for a legacy terminal row
  with no ``closed_at`` — the basis is null rather than a fabricated reason.
* Money-like totals are summed with ``Decimal`` and rounded explicitly; no
  float accumulation anywhere.
* ``severity_override_history`` is derived from the append-only audit rows
  ``case.severity_override_set`` / ``case.severity_override_cleared`` in the
  same mode, ordered ``created_at asc, id asc``.  It is the D-39 override
  history P1-17 requires: the ``after`` snapshot of a SET and the ``before``
  snapshot of a CLEARED supply ``level``/``raw``; ``reason`` is that action's
  own reason (the override reason on SET, the clear reason on CLEARED);
  ``actor_id``/``at`` come from the audit row.  A missing field stays null.

The service flushes/commits nothing except the audit entry added by
:func:`record_export_audit`; the route owns the transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.cases.status import TERMINAL_STATUSES
from app.core.context import get_request_id
from app.export.schemas import (
    CaseMetricAggregate,
    CaseMetricBuckets,
    CaseMetricExport,
    CaseMetricRow,
    SeverityOverrideHistoryEntry,
)
from app.models.cases import AcquisitionOpportunity, OpportunityAlert
from app.models.enums import (
    ActorType,
    AlertRelationship,
    Mode,
    OpportunityStatus,
)
from app.models.system import AuditLog
from app.models.weather import WeatherAlert

#: The three closed-cohort buckets and the one excluded ongoing bucket
#: (ADR-0020 §7.3). Every one of the five statuses maps explicitly:
#: ``ACQUIRED``/``CLOSED_WITHOUT_ACQUISITION`` for ``CLOSED`` (by acquired
#: volume), ``FAILED`` for ``FAILED``, ``IN_PROGRESS`` for OPEN/IN_PROGRESS/
#: IN_TRANSPORT. The map has no default fall-through: an unknown status raises.
OUTCOME_BUCKETS: tuple[str, ...] = (
    "ACQUIRED",
    "CLOSED_WITHOUT_ACQUISITION",
    "FAILED",
)
ALL_BUCKETS: tuple[str, ...] = (*OUTCOME_BUCKETS, "IN_PROGRESS")
_LEAD_QUANT = Decimal("0.01")
_RATE_QUANT = Decimal("0.0001")
_VOLUME_QUANT = Decimal("0.001")
_EFFORT_QUANT = Decimal("0.01")
_SECONDS_PER_MICROSECOND = Decimal(1_000_000)
_MICROSECONDS_PER_HOUR = Decimal(3_600_000_000)

#: The two append-only audit actions that carry severity-override history (D-39).
_OVERRIDE_SET = "case.severity_override_set"
_OVERRIDE_CLEARED = "case.severity_override_cleared"


class ExportRangeError(ValueError):
    """Raised when ``from`` is later than ``to`` (route maps it to ``422``)."""


@dataclass(frozen=True, slots=True)
class _ComputedRow:
    """One row with exact decimal metrics before JSON/CSV formatting."""

    case: AcquisitionOpportunity
    bucket: str
    lead_time_hours: Decimal | None
    lead_time_basis: str | None
    override_history: tuple[dict[str, Any], ...] = ()


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def conversion_bucket(case: AcquisitionOpportunity) -> str:
    """Map one case to its single bucket (ADR-0020 §7.3).

    The five statuses are exhaustive and every one is named explicitly. There is
    no default fall-through: an unknown stored status raises instead of silently
    counting as ``IN_PROGRESS`` (the v0.2 bug this replaces). ``FAILED`` and a
    ``CLOSED`` case without a positive acquired volume share the closed cohort's
    failure bucket but stay distinct statuses in the row.
    """

    status = OpportunityStatus(case.status)
    if status is OpportunityStatus.CLOSED:
        acquired = _decimal(case.acquired_volume_m3)
        return (
            "ACQUIRED" if acquired is not None and acquired > 0 else ("CLOSED_WITHOUT_ACQUISITION")
        )
    if status is OpportunityStatus.FAILED:
        return "FAILED"
    if status in {
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
    }:
        return "IN_PROGRESS"
    # Defensive: a value the enum does not know must never be counted as
    # ongoing. ``OpportunityStatus(case.status)`` already raises for garbage;
    # this guard covers a future sixth status added without updating this map.
    raise ValueError(f"no conversion bucket for status {case.status}")


def lead_time(
    case: AcquisitionOpportunity,
    trigger_fetched_at: datetime | None,
) -> tuple[Decimal | None, str | None]:
    """Return ``(lead_time_hours, basis)`` exactly as ADR-0013 §5 defines it."""

    status = OpportunityStatus(case.status)
    if status not in TERMINAL_STATUSES:
        return None, "NOT_TERMINAL"
    if trigger_fetched_at is None:
        return None, "NO_TRIGGER_ALERT"

    closed_at = _utc(case.closed_at)
    fetched_at = _utc(trigger_fetched_at)
    if closed_at is None or fetched_at is None:
        # A terminal legacy row without ``closed_at`` cannot produce a lead
        # time.  Report it as null with no fabricated basis (C-16).
        return None, None

    delta = closed_at - fetched_at
    microseconds = Decimal(
        delta.days * 86_400 + delta.seconds
    ) * _SECONDS_PER_MICROSECOND + Decimal(delta.microseconds)
    hours = microseconds / _MICROSECONDS_PER_HOUR
    return hours.quantize(_LEAD_QUANT, rounding=ROUND_HALF_UP), "TRIGGER_ALERT_FETCHED_AT"


def _scope_region_ids(user: CurrentUser) -> frozenset[str] | None:
    """Report scope: ADMIN sees every region; MANAGER only assigned regions."""

    if user.has_role("admin"):
        return None
    scope = user.region_scope
    return None if scope is None else frozenset(scope)


def _scope_uuids(scope: frozenset[str] | None) -> list[uuid.UUID] | None:
    if scope is None:
        return None
    ids: list[uuid.UUID] = []
    for value in scope:
        try:
            ids.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            # A malformed scope entry grants nothing; it never widens scope.
            continue
    return ids


def _load_cases(
    session: Session,
    *,
    mode: Mode,
    region_ids: list[uuid.UUID] | None,
    from_: datetime | None,
    to: datetime | None,
) -> list[AcquisitionOpportunity]:
    if region_ids is not None and not region_ids:
        return []

    statement = select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == mode)
    if region_ids is not None:
        statement = statement.where(AcquisitionOpportunity.region_id.in_(region_ids))
    if from_ is not None:
        statement = statement.where(AcquisitionOpportunity.created_at >= from_)
    if to is not None:
        statement = statement.where(AcquisitionOpportunity.created_at < to)
    statement = statement.order_by(
        AcquisitionOpportunity.created_at.asc(),
        AcquisitionOpportunity.id.asc(),
    )
    return list(session.scalars(statement))


def _trigger_fetched_at(
    session: Session,
    case_ids: Iterable[uuid.UUID],
    *,
    mode: Mode,
) -> dict[uuid.UUID, datetime]:
    """Earliest ``fetched_at`` across each case's ``TRIGGER`` links only.

    ``RELATED`` and ``OFFICIAL_CONTEXT`` rows never contribute (ADR-0013 §5).
    ``WeatherAlert.mode`` is part of the join so LIVE and REPLAY never mix.
    """

    ids = list(case_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(
            OpportunityAlert.opportunity_id,
            func.min(WeatherAlert.fetched_at),
        )
        .join(WeatherAlert, WeatherAlert.id == OpportunityAlert.alert_id)
        .where(
            OpportunityAlert.opportunity_id.in_(ids),
            OpportunityAlert.relationship == AlertRelationship.TRIGGER,
            WeatherAlert.mode == mode,
        )
        .group_by(OpportunityAlert.opportunity_id)
    ).all()
    return {case_id: fetched_at for case_id, fetched_at in rows if fetched_at is not None}


def _text(value: Any) -> str | None:
    """Pass a stored string through; anything else is ``None`` (never invented)."""

    return value if isinstance(value, str) else None


def _override_history(
    session: Session,
    case_ids: Iterable[uuid.UUID],
    *,
    mode: Mode,
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Per-case D-39 override history, ordered ``created_at asc, id asc``.

    Only the two override actions are read, only for the exported cases and
    only in the requested namespace, so LIVE and REPLAY history never mix.
    """

    ids = list(case_ids)
    if not ids:
        return {}

    rows = session.scalars(
        select(AuditLog)
        .where(
            AuditLog.mode == mode,
            AuditLog.entity_type == "case",
            AuditLog.entity_id.in_(ids),
            AuditLog.action.in_((_OVERRIDE_SET, _OVERRIDE_CLEARED)),
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    ).all()

    history: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for row in rows:
        if row.entity_id is None:
            continue
        cleared = row.action == _OVERRIDE_CLEARED
        state = row.before if cleared else row.after
        snapshot = state if isinstance(state, dict) else {}
        if cleared:
            # The clear action's own reason lives in ``after``; the override
            # being removed is described by ``before``.
            after = row.after if isinstance(row.after, dict) else {}
            reason = after.get("reason")
        else:
            reason = snapshot.get("severity_override_reason")
        history.setdefault(row.entity_id, []).append(
            {
                "level": _text(snapshot.get("human_severity_override")),
                "raw": _text(snapshot.get("human_severity_override_raw")),
                "reason": _text(reason),
                "actor_id": None if row.actor_id is None else str(row.actor_id),
                "at": _iso(_utc(row.created_at) or row.created_at),
                "action": "CLEARED" if cleared else "SET",
            }
        )
    return history


def _compute_rows(
    session: Session,
    cases: list[AcquisitionOpportunity],
    *,
    mode: Mode,
) -> list[_ComputedRow]:
    trigger_map = _trigger_fetched_at(session, (case.id for case in cases), mode=mode)
    history_map = _override_history(session, (case.id for case in cases), mode=mode)
    computed: list[_ComputedRow] = []
    for case in cases:
        value, basis = lead_time(case, trigger_map.get(case.id))
        computed.append(
            _ComputedRow(
                case=case,
                bucket=conversion_bucket(case),
                lead_time_hours=value,
                lead_time_basis=basis,
                override_history=tuple(history_map.get(case.id, ())),
            )
        )
    return computed


def _as_float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _row_out(row: _ComputedRow) -> CaseMetricRow:
    case = row.case
    status = OpportunityStatus(case.status)
    return CaseMetricRow(
        case_id=case.id,
        case_key=case.case_key,
        reference=case.reference,
        region_id=case.region_id,
        status=status,
        conversion_bucket=row.bucket,  # type: ignore[arg-type]
        created_at=_utc(case.created_at),
        # The contract publishes ``closed_at`` only for the three terminal
        # statuses.  A legacy row that disagrees is reported (not normalised).
        closed_at=_utc(case.closed_at) if status in TERMINAL_STATUSES else None,
        lead_time_hours=_as_float(row.lead_time_hours),
        lead_time_basis=row.lead_time_basis,  # type: ignore[arg-type]
        acquired_volume_m3=_as_float(_decimal(case.acquired_volume_m3)),
        effort_hours=_as_float(_decimal(case.effort_hours)),
        human_severity_override=case.human_severity_override,
        human_severity_override_raw=case.human_severity_override_raw,
        severity_override_history=[
            SeverityOverrideHistoryEntry(**entry) for entry in row.override_history
        ],
        mode=Mode(case.mode),
    )


def aggregate(rows: list[_ComputedRow]) -> CaseMetricAggregate:
    """Build the contract aggregate with explicit ``Decimal`` arithmetic."""

    counts = {bucket: 0 for bucket in ALL_BUCKETS}
    lead_values: list[Decimal] = []
    volume_total = Decimal(0)
    effort_total = Decimal(0)

    for row in rows:
        counts[row.bucket] = counts.get(row.bucket, 0) + 1
        if row.lead_time_hours is not None:
            lead_values.append(row.lead_time_hours)
        volume = _decimal(row.case.acquired_volume_m3)
        if volume is not None:
            volume_total += volume
        effort = _decimal(row.case.effort_hours)
        if effort is not None:
            effort_total += effort

    cohort_size = len(rows)
    closed_cohort_size = sum(counts[bucket] for bucket in OUTCOME_BUCKETS)
    if closed_cohort_size > 0:
        conversion_rate: float | None = float(
            (Decimal(counts["ACQUIRED"]) / Decimal(closed_cohort_size)).quantize(
                _RATE_QUANT, rounding=ROUND_HALF_UP
            )
        )
    else:
        conversion_rate = None

    lead_count = len(lead_values)
    if lead_count > 0:
        lead_mean: float | None = float(
            (sum(lead_values, Decimal(0)) / Decimal(lead_count)).quantize(
                _LEAD_QUANT, rounding=ROUND_HALF_UP
            )
        )
    else:
        lead_mean = None

    return CaseMetricAggregate(
        cohort_size=cohort_size,
        buckets=CaseMetricBuckets(**counts),
        closed_cohort_size=closed_cohort_size,
        conversion_rate=conversion_rate,
        lead_time_hours_count=lead_count,
        lead_time_hours_mean=lead_mean,
        acquired_volume_m3_total=float(
            volume_total.quantize(_VOLUME_QUANT, rounding=ROUND_HALF_UP)
        ),
        effort_hours_total=float(effort_total.quantize(_EFFORT_QUANT, rounding=ROUND_HALF_UP)),
    )


def resolve_scope(
    user: CurrentUser, requested_region_id: uuid.UUID | None
) -> list[uuid.UUID] | None:
    """Server-side region scope intersected with the optional filter.

    ``None`` means unrestricted (ADMIN).  An empty list means "no permitted
    region", which the caller must render as an empty result — never an
    all-clear (C-09).
    """

    scope = _scope_region_ids(user)
    allowed = _scope_uuids(scope)
    if requested_region_id is None:
        return allowed
    if allowed is not None and requested_region_id not in allowed:
        return []
    return [requested_region_id]


def validate_range(
    from_: datetime | None, to: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Normalise naive bounds to UTC and reject an inverted range."""

    start = _utc(from_)
    end = _utc(to)
    if start is not None and end is not None and start > end:
        raise ExportRangeError("from must not be later than to")
    return start, end


def build_export(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode,
    region_id: uuid.UUID | None,
    from_: datetime | None,
    to: datetime | None,
    now: datetime,
) -> CaseMetricExport:
    """Read every in-scope case and build rows plus the aggregate."""

    start, end = validate_range(from_, to)
    region_ids = resolve_scope(user, region_id)
    cases = _load_cases(session, mode=mode, region_ids=region_ids, from_=start, to=end)
    computed = _compute_rows(session, cases, mode=mode)
    return CaseMetricExport(
        generated_at=_utc(now) or now,
        mode=mode,
        items=[_row_out(row) for row in computed],
        aggregate=aggregate(computed),
    )


def export_filters(
    *,
    mode: Mode,
    region_id: uuid.UUID | None,
    from_: datetime | None,
    to: datetime | None,
) -> dict[str, Any]:
    """The exact filter set recorded on the ``case.exported`` audit row."""

    return {
        "region_id": None if region_id is None else str(region_id),
        "from": None if from_ is None else _iso(from_),
        "to": None if to is None else _iso(to),
        "mode": Mode(mode).value,
    }


def _iso(value: datetime) -> str:
    normalized = _utc(value) or value
    return normalized.isoformat().replace("+00:00", "Z")


def record_export_audit(
    session: Session,
    user: CurrentUser,
    *,
    filters: dict[str, Any],
    export_format: str,
    row_count: int,
    mode: Mode,
) -> AuditLog:
    """Append the single ``case.exported`` audit row (BR-09).

    ``after`` holds filters, format and row count; no case content, no secret
    and no file path is written.  Callers commit in the same transaction.
    """

    entry = AuditLog(
        actor_type=ActorType.USER,
        actor_id=user.id,
        action="case.exported",
        entity_type="export",
        entity_id=None,
        before=None,
        after={
            "filters": filters,
            "format": export_format,
            "row_count": int(row_count),
        },
        request_id=(get_request_id() or "-")[:128],
        mode=mode,
    )
    session.add(entry)
    return entry


__all__ = [
    "ALL_BUCKETS",
    "OUTCOME_BUCKETS",
    "TERMINAL_STATUSES",
    "ExportRangeError",
    "aggregate",
    "build_export",
    "conversion_bucket",
    "export_filters",
    "lead_time",
    "record_export_audit",
    "resolve_scope",
    "validate_range",
]
