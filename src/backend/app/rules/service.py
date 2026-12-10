"""Admin threshold read/edit service (P1-15, ADR-0010 §2-§3).

Reads resolve the effective rows at ``as_of`` and, on request, the append-only
history.  The only mutation is an insert of ``version = max + 1``: there is no
update or delete path anywhere in this module (append-only, BR-09).  Every
accepted edit writes exactly one ``USER`` audit row in the same transaction and
the API refuses ``REPLAY`` targets because those rows are seed-owned (AC-17).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.core.context import get_request_id
from app.core.errors import AppError, Conflict, NotFound
from app.models.enums import ActorType, HazardClass, ImpactTier, Mode
from app.models.reference import Region
from app.models.rules import RuleThreshold
from app.models.system import AuditLog

from .classification import resolve_threshold_classification
from .schemas import ThresholdCreate, ThresholdListOut, ThresholdOut
from .thresholds import (
    list_threshold_versions,
    resolve_effective_thresholds,
    rule_coverage,
    utc_instant,
)


def request_id() -> str:
    return get_request_id() or "-"


def resolve_as_of(as_of: datetime | None) -> datetime:
    """Default the resolution clock at the API edge; modules never read it."""

    if as_of is None:
        return datetime.now(UTC)
    try:
        return utc_instant(as_of)
    except (TypeError, ValueError) as exc:
        raise AppError(
            "as_of must be timezone-aware UTC",
            code="VALIDATION_ERROR",
            status_code=422,
        ) from exc


def _version_payload(row: RuleThreshold) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "mode": row.mode.value if isinstance(row.mode, Mode) else str(row.mode),
        "region_id": str(row.region_id),
        "rule_id": row.rule_id,
        "version": row.version,
        "metric": row.metric.value if hasattr(row.metric, "value") else str(row.metric),
        "comparator": row.comparator.value if hasattr(row.comparator, "value") else row.comparator,
        "threshold_value": float(row.threshold_value) if row.threshold_value is not None else None,
        "window_hours": row.window_hours,
        "weather_codes": list(row.weather_codes or ()),
        "all_of_rule_ids": list(row.all_of_rule_ids or ()),
        "severity": row.severity,
        "enabled": row.enabled,
        "effective_from": row.effective_from.isoformat(),
        "created_by": str(row.created_by) if row.created_by else None,
        "note": row.note,
        "hazard_class": row.hazard_class.value
        if hasattr(row.hazard_class, "value")
        else row.hazard_class,
        "impact_tier": row.impact_tier.value
        if hasattr(row.impact_tier, "value")
        else row.impact_tier,
    }


def _region_row(session: Session, region_id: uuid.UUID) -> Region:
    region = session.get(Region, region_id)
    if region is None:
        raise NotFound("Region not found")
    return region


def get_thresholds(
    session: Session,
    user: CurrentUser,
    *,
    region_id: uuid.UUID,
    mode: Mode,
    as_of: datetime | None,
    include_history: bool,
) -> ThresholdListOut:
    """Return effective rows, coverage and optional history for one region."""

    _region_row(session, region_id)
    ensure_region_access(user, region_id)

    resolved_as_of = resolve_as_of(as_of)
    effective = resolve_effective_thresholds(
        session, region_id=region_id, mode=mode, as_of=resolved_as_of
    )
    coverage = rule_coverage(session, region_id=region_id, mode=mode, as_of=resolved_as_of)
    history = (
        [
            ThresholdOut.from_row(row)
            for row in list_threshold_versions(session, region_id=region_id, mode=mode)
        ]
        if include_history
        else None
    )
    return ThresholdListOut(
        region_id=region_id,
        mode=mode,
        as_of=resolved_as_of,
        coverage=coverage.state,
        effective=[
            ThresholdOut(
                id=threshold.id,
                mode=threshold.mode,
                region_id=threshold.region_id,
                rule_id=threshold.rule_id,
                version=threshold.version,
                metric=threshold.metric,
                comparator=threshold.comparator,
                threshold_value=float(threshold.threshold_value)
                if threshold.threshold_value is not None
                else None,
                window_hours=threshold.window_hours,
                weather_codes=list(threshold.weather_codes),
                all_of_rule_ids=list(threshold.all_of_rule_ids),
                severity=threshold.severity,
                enabled=threshold.enabled,
                effective_from=threshold.effective_from,
                created_by=threshold.created_by,
                created_at=threshold.created_at,
                note=threshold.note,
                hazard_class=HazardClass(threshold.hazard_class),
                impact_tier=ImpactTier(threshold.impact_tier),
            )
            for threshold in effective
        ],
        history=history,
    )


def _next_version(session: Session, *, mode: Mode, region_id: uuid.UUID, rule_id: str) -> int:
    highest = session.scalar(
        select(func.coalesce(func.max(RuleThreshold.version), 0)).where(
            RuleThreshold.mode == mode,
            RuleThreshold.region_id == region_id,
            RuleThreshold.rule_id == rule_id,
        )
    )
    return int(highest or 0) + 1


def _latest_version(
    session: Session, *, mode: Mode, region_id: uuid.UUID, rule_id: str
) -> RuleThreshold | None:
    return session.scalars(
        select(RuleThreshold)
        .where(
            RuleThreshold.mode == mode,
            RuleThreshold.region_id == region_id,
            RuleThreshold.rule_id == rule_id,
        )
        .order_by(RuleThreshold.version.desc())
        .limit(1)
    ).first()


def create_threshold(session: Session, user: CurrentUser, payload: ThresholdCreate) -> ThresholdOut:
    """Insert the next version of a LIVE threshold and audit it once.

    A concurrent editor that computes the same version loses the unique
    constraint; it receives ``409`` rather than a ``500``.
    """

    if payload.mode is not Mode.LIVE:
        # ADR-0010 §3: REPLAY thresholds are seed-owned and reset with the
        # scenario; an admin edit must never change a replay rerun (AC-17).
        raise Conflict("REPLAY thresholds are seed-owned and cannot be edited through the API")

    region = _region_row(session, payload.region_id)
    ensure_region_access(user, payload.region_id)
    if region.mode is not Mode.LIVE:
        raise Conflict("Thresholds can only be edited for LIVE regions")

    version = _next_version(
        session,
        mode=Mode.LIVE,
        region_id=payload.region_id,
        rule_id=payload.rule_id,
    )
    previous = _latest_version(
        session,
        mode=Mode.LIVE,
        region_id=payload.region_id,
        rule_id=payload.rule_id,
    )
    before = _version_payload(previous) if previous is not None else None

    hazard_class, impact_tier = resolve_threshold_classification(
        metric=payload.metric,
        hazard_class=payload.hazard_class,
        impact_tier=payload.impact_tier,
    )

    row = RuleThreshold(
        mode=Mode.LIVE,
        region_id=payload.region_id,
        rule_id=payload.rule_id,
        version=version,
        metric=payload.metric,
        comparator=payload.comparator,
        threshold_value=payload.threshold_value,
        window_hours=payload.window_hours,
        weather_codes=payload.weather_codes,
        all_of_rule_ids=payload.all_of_rule_ids,
        severity=payload.severity,
        enabled=payload.enabled,
        effective_from=payload.effective_from,
        created_by=user.id,
        note=payload.note,
        hazard_class=hazard_class,
        impact_tier=impact_tier,
    )
    session.add(row)
    try:
        session.flush()
        session.refresh(row)
    except IntegrityError as exc:
        session.rollback()
        raise Conflict(
            "Threshold version conflict; another edit inserted the same version"
        ) from exc

    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action="rule_threshold.created",
            entity_type="RuleThreshold",
            entity_id=row.id,
            before=before,
            after=_version_payload(row),
            request_id=request_id()[:128],
            mode=Mode.LIVE,
        )
    )
    session.commit()
    return ThresholdOut.from_row(row)


__all__ = [
    "create_threshold",
    "get_thresholds",
    "request_id",
    "resolve_as_of",
]
