"""Warning persistence: idempotent upsert, version history and expiry sweep.

Design (ADR-0011, ``specs/07`` §5, ``specs/03`` §2.3, §7):

* ``weather_alerts`` is the current-state row, unique per
  ``(mode, provider, source_record_id)``.  Re-ingesting the same payload
  updates provenance (``fetched_at``/``ingestion_run_id``/``raw_json``) without
  creating a row or a version (AC-03).
* ``warning_versions`` is append-only.  A version is written only when a
  normalized material field or the effective status changes; every version
  writes exactly one ``SYSTEM`` audit row.
* Terminal states (``CANCELLED``, ``EXPIRED``) are materialized, never deleted.
  A clock-driven bounded sweep turns due warnings into ``EXPIRED`` (ADR-0011
  §4) and is idempotent.
* Every write is mode-scoped; a LIVE call never reads or writes REPLAY rows
  (C-04).  Single-flight is the scheduler's responsibility (T1-06); this module
  is safe to retry, not safe to run concurrently for the same feed without that
  lock.

Record normalization happens here and nowhere else:

* ``area_geojson`` is validated (:mod:`app.warnings.geometry`); a malformed or
  unsupported geometry is stored as ``null`` and the warning is ``PARTIAL`` —
  never dropped, never written unvalidated (``specs/03`` §11). A valid provider
  ``Point`` is a location, not an area, and is stored as-is (ADR-0018 §3.1);
* a missing expiry stays ``null`` (``UNKNOWN``, C-09), and a provider-supplied
  ``valid_to`` that is not after ``valid_from`` is discarded rather than
  invented;
* a missing headline gets the explicit absence label
  :data:`app.warnings.types.MISSING_HEADLINE`, never a synthesised sentence.

Provenance refresh on an otherwise identical payload updates ``fetched_at``,
``ingestion_run_id`` and ``raw_json`` but writes **no** version and no audit row
(AC-03).  The ADR-0011 invariant is therefore read as "the alert equals its
highest version on the material snapshot fields" (status, severity, urgency,
certainty, headline, description, area, validity); ``fetched_at`` is
provenance, not a material snapshot field (§2 of the ADR).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.warnings.types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningProvider,
    WarningRecord,
    coerce_mode,
)
from app.models.enums import ActorType, IngestionStatus, WarningStatus
from app.models.enums import Mode as DbMode
from app.models.reference import Region
from app.models.system import AuditLog
from app.models.weather import (
    AlertKind,
    IngestionRun,
    WarningChangeType,
    WarningVersion,
    WeatherAlert,
)
from app.notifications.service import emit_stale_data

from .assignment import Assignment, AssignmentOutcome, assign_region
from .geometry import GeometryError, validate_area_geometry
from .queries import get_official_alert
from .types import (
    MATERIAL_FIELDS,
    MISSING_HEADLINE,
    UNKNOWN_ALERT_TYPE,
    ExpirySweepOutcome,
    WarningIngestOutcome,
)

logger = logging.getLogger("app.warnings.ingest")

DEFAULT_SWEEP_LIMIT = 200
MAX_SWEEP_LIMIT = 1000
_MAX_ERROR_DETAIL = 2000
_MAX_PROVIDER_LENGTH = 64
_MAX_SOURCE_ID_LENGTH = 255
_MAX_ALERT_TYPE_LENGTH = 64
_MAX_SEVERITY_LENGTH = 32
_MAX_HEADLINE_LENGTH = 512
_MAX_DEDUP_KEY_LENGTH = 128

_STATUS_RANK: dict[AlertStatus, int] = {
    AlertStatus.ACTIVE: 0,
    AlertStatus.UPDATED: 1,
    AlertStatus.EXPIRED: 2,
    AlertStatus.CANCELLED: 3,
}

_AUDIT_ACTIONS: dict[WarningChangeType, str] = {
    WarningChangeType.CREATED: "warning.ingested",
    WarningChangeType.UPDATED: "warning.updated",
    WarningChangeType.CANCELLED: "warning.cancelled",
    WarningChangeType.EXPIRED: "warning.expired",
}


class WarningRecordRejected(ValueError):
    """A normalized record cannot be stored without inventing data."""


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


def _utc_now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("reference instant must be timezone-aware UTC")
    return value.astimezone(UTC)


def business_key(provider: str, source_record_id: str) -> str:
    """Stable official-warning key ``provider:source_record_id`` (``specs/03`` §7).

    ``weather_alerts.dedup_key`` is ``varchar(128)``; a CAP identifier can be
    longer than that.  The exact key is kept whenever it fits, otherwise a
    deterministic SHA-256 key is used so identity is never truncated.
    """

    raw = f"{provider}:{source_record_id}"
    if len(raw) <= _MAX_DEDUP_KEY_LENGTH:
        return raw
    digest = hashlib.sha256(f"{provider}\x1f{source_record_id}".encode()).hexdigest()
    return f"sha256:{digest}"


def _clip(value: str | None, length: int) -> str | None:
    if value is None:
        return None
    return value[:length]


def _canonical(value: Any) -> Any:
    """Make JSON-like values comparable without key-order noise."""

    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def dedupe_warning_records(
    records: Iterable[WarningRecord],
) -> tuple[WarningRecord, ...]:
    """Collapse provider duplicates by ``provider + source_record_id``.

    The winner is deterministic: the most recently fetched record, then the
    latest validity start, then the most terminal status, then the record that
    carries an expiry.  Output order follows first appearance so re-ingest
    outcomes stay stable.
    """

    winners: dict[tuple[str, str], WarningRecord] = {}
    order: list[tuple[str, str]] = []
    for record in records:
        key = (record.provider, record.source_record_id)
        current = winners.get(key)
        if current is None:
            winners[key] = record
            order.append(key)
            continue
        if _dedupe_rank(record) >= _dedupe_rank(current):
            winners[key] = record
    return tuple(winners[key] for key in order)


def _dedupe_rank(record: WarningRecord) -> tuple[Any, ...]:
    return (
        record.fetched_at,
        record.valid_from,
        _STATUS_RANK[record.status],
        record.valid_to is not None,
        record.valid_to if record.valid_to is not None else record.valid_from,
    )


# ---------------------------------------------------------------------------
# Row snapshots
# ---------------------------------------------------------------------------


def _audit_payload(alert: WeatherAlert) -> dict[str, Any]:
    return {
        "status": alert.status.value,
        "severity": alert.severity,
        "valid_to": alert.valid_to.isoformat() if alert.valid_to else None,
    }


def _changed_fields(existing: WeatherAlert, values: dict[str, Any]) -> list[str]:
    changed: list[str] = []
    for name in MATERIAL_FIELDS:
        before = getattr(existing, name)
        after = values[name]
        if name == "area_geojson":
            if _canonical(before) != _canonical(after):
                changed.append(name)
        elif before != after:
            changed.append(name)
    return changed


def _transition(
    existing: WeatherAlert | None,
    record: WarningRecord,
    values: dict[str, Any],
) -> tuple[WarningStatus, list[str], bool]:
    """Resolve the effective status and the changed field names.

    Returns ``(target_status, changed_fields, status_changed)``.  Terminal
    provider states always win; a provider revision sets ``UPDATED``; an
    identical re-fetch changes nothing (ADR-0011 §2-§3).
    """

    incoming = WarningStatus(record.status.value)
    if existing is None:
        return incoming, [], True

    changed = _changed_fields(existing, values)
    status_changed = False
    target = existing.status

    if incoming is WarningStatus.CANCELLED:
        if existing.status is not WarningStatus.CANCELLED:
            target = WarningStatus.CANCELLED
            status_changed = True
    elif incoming is WarningStatus.EXPIRED:
        if existing.status is not WarningStatus.EXPIRED:
            target = WarningStatus.EXPIRED
            status_changed = True
    elif changed:
        target = WarningStatus.UPDATED
        status_changed = existing.status is not WarningStatus.UPDATED
    elif incoming is WarningStatus.UPDATED and existing.status is WarningStatus.ACTIVE:
        target = WarningStatus.UPDATED
        status_changed = True

    if status_changed:
        changed = [*changed, "status"]
    return target, changed, status_changed


def _next_version_no(session: Session, alert_id: uuid.UUID, mode: DbMode) -> int:
    highest = session.scalar(
        select(func.coalesce(func.max(WarningVersion.version_no), 0)).where(
            WarningVersion.mode == mode,
            WarningVersion.alert_id == alert_id,
        )
    )
    return int(highest or 0) + 1


def _add_version(
    session: Session,
    alert: WeatherAlert,
    *,
    version_no: int,
    change_type: WarningChangeType,
    changed_fields: Sequence[str],
    fetched_at: datetime,
    run_id: uuid.UUID | None,
    mode: DbMode,
) -> WarningVersion:
    version = WarningVersion(
        mode=mode,
        alert_id=alert.id,
        version_no=version_no,
        change_type=change_type,
        status=alert.status,
        severity=alert.severity,
        urgency=alert.urgency,
        certainty=alert.certainty,
        headline=alert.headline,
        description=alert.description,
        area_geojson=alert.area_geojson,
        valid_from=alert.valid_from,
        valid_to=alert.valid_to,
        fetched_at=fetched_at,
        ingestion_run_id=run_id,
        changed_fields=list(changed_fields),
    )
    session.add(version)
    return version


def _add_audit(
    session: Session,
    alert: WeatherAlert,
    *,
    action: str,
    before: dict[str, Any] | None,
    after: dict[str, Any],
    request_id: str,
    mode: DbMode,
) -> None:
    session.add(
        AuditLog(
            actor_type=ActorType.SYSTEM,
            actor_id=None,
            action=action,
            entity_type="weather_alert",
            entity_id=alert.id,
            before=before,
            after=after,
            request_id=request_id[:128],
            mode=mode,
        )
    )


# ---------------------------------------------------------------------------
# Record mapping
# ---------------------------------------------------------------------------


def _normalized_values(
    record: WarningRecord,
    *,
    region_id: uuid.UUID | None,
) -> tuple[dict[str, Any], GeometryError | None]:
    provider = record.provider.strip()
    source_id = record.source_record_id
    if len(source_id) > _MAX_SOURCE_ID_LENGTH:
        raise WarningRecordRejected("source_record_id exceeds the column length")
    if not provider:
        raise WarningRecordRejected("provider is empty")

    alert_type = (record.alert_type or "").strip()[:_MAX_ALERT_TYPE_LENGTH] or (UNKNOWN_ALERT_TYPE)
    headline = (
        (record.headline or "").strip()
        or (record.alert_type or "").strip()
        or (record.area_description or "").strip()
        or MISSING_HEADLINE
    )
    area_geojson, geometry_error = validate_area_geometry(record.area_geojson)
    valid_to = record.valid_to
    if valid_to is not None and valid_to <= record.valid_from:
        # Never invent or store an inverted validity window; expiry is UNKNOWN.
        valid_to = None

    values = {
        "provider": provider[:_MAX_PROVIDER_LENGTH],
        "source_record_id": source_id,
        "dedup_key": business_key(provider, source_id),
        "alert_type": alert_type,
        "severity": _clip(record.severity, _MAX_SEVERITY_LENGTH),
        "urgency": _clip(record.urgency, _MAX_SEVERITY_LENGTH),
        "certainty": _clip(record.certainty, _MAX_SEVERITY_LENGTH),
        "headline": headline[:_MAX_HEADLINE_LENGTH],
        "description": record.description,
        "area_geojson": area_geojson,
        "valid_from": record.valid_from,
        "valid_to": valid_to,
        "fetched_at": record.fetched_at,
        "raw_json": record.raw_json,
        # National providers keep the region the adapter was asked to fetch.
        # Overlay assignment is geometry-derived in ``_apply_record`` below.
        "region_id": region_id,
    }
    return values, geometry_error


def _is_point_geometry(geometry: dict[str, Any] | None) -> bool:
    return isinstance(geometry, dict) and geometry.get("type") == "Point"


def _log_point_assignment(
    assignment: Assignment,
    *,
    provider: str,
    source_record_id: str,
) -> None:
    """Log the regional decision without coordinates (contract §2.4)."""

    region_code = (
        assignment.candidates[0] if assignment.outcome is AssignmentOutcome.ASSIGNED else None
    )
    # INFO, structured fields only: codes and outcome, never coordinates.
    logger.info(
        "warning_point_assignment",
        extra={
            "event": "warning_point_assignment",
            "provider": provider,
            "source_record_id": source_record_id,
            "outcome": assignment.outcome.value,
            "candidates": list(assignment.candidates),
            "invalid_regions": list(assignment.invalid_regions),
            "region_code": region_code,
        },
    )


def _apply_record(
    session: Session,
    record: WarningRecord,
    *,
    region_id: uuid.UUID | None,
    run_id: uuid.UUID,
    db_mode: DbMode,
    request_id: str,
    invalid_regions_out: set[str] | None = None,
) -> tuple[WarningChangeType | None, GeometryError | None]:
    """Insert or update one warning and append history when material.

    Returns ``(None, geometry_error)`` when the payload is byte-identical on
    every material field (provenance refresh only).  A provider geometry that
    cannot be stored is nulled, reported to the caller and the warning is still
    persisted as ``PARTIAL`` (C-09) - it is never dropped.

    Raises :class:`WarningRecordRejected` for a record that cannot be stored
    faithfully; the caller isolates it with a savepoint and counts it skipped.
    """

    values, geometry_error = _normalized_values(record, region_id=region_id)
    derived_region = False
    if record.is_overlay:
        if _is_point_geometry(values["area_geojson"]):
            assignment = assign_region(session, values["area_geojson"], mode=db_mode)
            values["region_id"] = assignment.region_id
            derived_region = True
            if invalid_regions_out is not None:
                invalid_regions_out.update(assignment.invalid_regions)
            _log_point_assignment(
                assignment,
                provider=values["provider"],
                source_record_id=values["source_record_id"],
            )
        else:
            # An overlay area (for example a cyclone polygon) is a legitimate
            # multi-region area; keep the historical NULL and match by geometry.
            values["region_id"] = None
    existing = get_official_alert(
        session,
        provider=values["provider"],
        source_record_id=values["source_record_id"],
        mode=db_mode.value,
        for_update=True,
    )

    target, changed_fields, status_changed = _transition(existing, record, values)

    if existing is None:
        alert = WeatherAlert(
            provider=values["provider"],
            source_record_id=values["source_record_id"],
            dedup_key=values["dedup_key"],
            alert_kind=AlertKind.OFFICIAL,
            alert_type=values["alert_type"],
            severity=values["severity"],
            urgency=values["urgency"],
            certainty=values["certainty"],
            headline=values["headline"],
            description=values["description"],
            area_geojson=values["area_geojson"],
            region_id=values["region_id"],
            valid_from=values["valid_from"],
            valid_to=values["valid_to"],
            status=target,
            fetched_at=values["fetched_at"],
            raw_json=values["raw_json"],
            ingestion_run_id=run_id,
            mode=db_mode,
        )
        session.add(alert)
        session.flush()
        _add_version(
            session,
            alert,
            version_no=1,
            change_type=WarningChangeType.CREATED,
            changed_fields=(),
            fetched_at=values["fetched_at"],
            run_id=run_id,
            mode=db_mode,
        )
        _add_audit(
            session,
            alert,
            action=_AUDIT_ACTIONS[WarningChangeType.CREATED],
            before=None,
            after=_audit_payload(alert),
            request_id=request_id,
            mode=db_mode,
        )
        return WarningChangeType.CREATED, geometry_error

    material_change = bool(changed_fields) or status_changed
    if not material_change:
        # AC-03: identical payload refreshes provenance only; no version and no
        # audit row.  The alert still equals its highest version on material
        # fields (ADR-0011 invariant).
        existing.fetched_at = values["fetched_at"]
        existing.ingestion_run_id = run_id
        existing.raw_json = values["raw_json"]
        if existing.region_id is None and values["region_id"] is not None:
            # Fill a missing assignment; an existing one is left alone when
            # the geometry did not change (ADR-0018 §11 R3 accepts lag).
            existing.region_id = values["region_id"]
        session.flush()
        return None, geometry_error

    before = _audit_payload(existing)
    for name in (
        "severity",
        "urgency",
        "certainty",
        "headline",
        "description",
        "area_geojson",
        "valid_from",
        "valid_to",
        "fetched_at",
        "raw_json",
    ):
        setattr(existing, name, values[name])
    existing.ingestion_run_id = run_id
    if derived_region or values["region_id"] is not None:
        # A point's assignment is a pure function of the stored geometry and the
        # region snapshot at ingestion time (ADR-0018 §3.3). It is updated with
        # a material geometry change but never writes a version by itself.
        # A stale assignment is deliberately not cleared when the geometry is
        # unchanged (ADR-0018 §11 R3 accepts ingestion-time lag); only a
        # material geometry change re-runs assignment.
        existing.region_id = values["region_id"]
    existing.status = target

    version_no = _next_version_no(session, existing.id, db_mode)
    if status_changed and target is WarningStatus.CANCELLED:
        change_type = WarningChangeType.CANCELLED
    elif status_changed and target is WarningStatus.EXPIRED:
        change_type = WarningChangeType.EXPIRED
    else:
        change_type = WarningChangeType.UPDATED

    session.flush()
    _add_version(
        session,
        existing,
        version_no=version_no,
        change_type=change_type,
        changed_fields=changed_fields,
        fetched_at=values["fetched_at"],
        run_id=run_id,
        mode=db_mode,
    )
    _add_audit(
        session,
        existing,
        action=_AUDIT_ACTIONS[change_type],
        before=before,
        after=_audit_payload(existing),
        request_id=request_id,
        mode=db_mode,
    )
    return change_type, geometry_error


# ---------------------------------------------------------------------------
# Ingestion run lifecycle
# ---------------------------------------------------------------------------


def _format_errors(errors: Sequence[WarningError]) -> str | None:
    if not errors:
        return None
    parts: list[str] = []
    for error in errors:
        text = f"{error.code}: {error.message}"
        if error.source_record_id:
            text += f" (source: {error.source_record_id})"
        parts.append(text)
    return "; ".join(parts)[:_MAX_ERROR_DETAIL]


def _health_error_code(health: FeedHealth) -> str | None:
    return {
        FeedHealth.OK: None,
        FeedHealth.PARTIAL: "partial_feed",
        FeedHealth.STALE: "stale_feed",
        FeedHealth.FAILED: "feed_failed",
        FeedHealth.UNKNOWN: "coverage_unknown",
    }[health]


def _resolve_run_status(
    health: FeedHealth,
    *,
    persisted: int,
    record_errors: int,
    batch_errors: int,
) -> IngestionStatus:
    if health is FeedHealth.UNKNOWN:
        return IngestionStatus.FAILED
    if health is FeedHealth.FAILED:
        return IngestionStatus.FAILED
    if health is FeedHealth.STALE:
        return IngestionStatus.PARTIAL if persisted else IngestionStatus.FAILED
    if health is FeedHealth.PARTIAL:
        return IngestionStatus.PARTIAL
    if record_errors or batch_errors:
        return IngestionStatus.PARTIAL
    return IngestionStatus.SUCCESS


def _create_run(
    session: Session,
    *,
    provider: str,
    started_at: datetime,
    db_mode: DbMode,
) -> uuid.UUID:
    run = IngestionRun(
        provider=provider[:_MAX_PROVIDER_LENGTH],
        started_at=started_at,
        status=IngestionStatus.RUNNING,
        records_in=0,
        records_upserted=0,
        mode=db_mode,
    )
    session.add(run)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return run.id


def _finalize_run(
    session: Session,
    run_id: uuid.UUID,
    *,
    status: IngestionStatus,
    records_in: int,
    records_upserted: int,
    error_code: str | None,
    error_detail: str | None,
    finished_at: datetime,
) -> None:
    try:
        run = session.get(IngestionRun, run_id)
        if run is None:
            raise LookupError("ingestion run disappeared before finalisation")
        run.status = status
        run.finished_at = finished_at
        run.records_in = records_in
        run.records_upserted = records_upserted
        run.error_code = error_code
        run.error_detail = error_detail
        session.commit()
    except Exception as exc:
        logger.error(
            "warning_run_finalize_failed",
            extra={
                "event": "warning_run_finalize_failed",
                "error_type": type(exc).__name__,
            },
        )
        with contextlib.suppress(Exception):
            session.rollback()
        with contextlib.suppress(Exception):
            run = session.get(IngestionRun, run_id)
            if run is not None:
                run.status = IngestionStatus.FAILED
                run.finished_at = finished_at
                run.records_in = records_in
                run.records_upserted = records_upserted
                run.error_code = error_code or "finalize_failed"
                run.error_detail = error_detail
                session.commit()


def ingest_warning_batch(
    session: Session,
    batch: WarningBatch,
    *,
    region_code: str | None = None,
    mode: Mode | str | None = None,
    now: datetime | None = None,
) -> WarningIngestOutcome:
    """Persist one normalized provider batch for a single mode.

    Never raises for provider-shaped data: a record that cannot be stored is
    skipped and counted, and the run is still finalised so the caller's loop
    survives.  Database-level failures are rolled back and surfaced as a
    ``FAILED`` run.
    """

    batch_mode = coerce_mode(batch.mode)
    if mode is not None and coerce_mode(mode) is not batch_mode:
        raise ValueError("batch mode and requested mode differ (C-04)")
    db_mode = DbMode(batch_mode.value)
    started_at = _utc_now(now if now is not None else batch.fetched_at)
    provider = batch.source
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("warning batch source must be a non-empty provider id")

    region_uuid = _resolve_region_id(session, region_code, db_mode)
    run_id = _create_run(
        session,
        provider=provider,
        started_at=started_at,
        db_mode=db_mode,
    )
    request_id = f"warnings-ingest:{run_id}"

    records = dedupe_warning_records(batch.records)
    records_in = len(batch.records)

    batch_errors = list(batch.errors)
    if batch.partial and not batch_errors:
        batch_errors.append(
            WarningError(
                code="partial_batch",
                message="provider reported partial coverage (for example missing geometry)",
            )
        )

    record_errors: list[WarningError] = []
    discarded_geometry: list[str] = []
    invalid_region_codes: set[str] = set()
    counts: dict[str, int] = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "cancelled": 0,
        "expired": 0,
        "skipped": 0,
    }

    try:
        for record in records:
            if record.area_geojson is not None:
                cleaned, geometry_error = validate_area_geometry(record.area_geojson)
                if cleaned is None:
                    # Stored as null with the warning kept; the run is PARTIAL and
                    # carries the specific geometry code, so a malformed provider
                    # area is never reported as a fully successful run.
                    discarded_geometry.append(
                        geometry_error.code if geometry_error else "invalid_geometry"
                    )
            try:
                with session.begin_nested():
                    result, geometry_error = _apply_record(
                        session,
                        record,
                        region_id=region_uuid,
                        run_id=run_id,
                        db_mode=db_mode,
                        request_id=request_id,
                        invalid_regions_out=invalid_region_codes,
                    )
            except WarningRecordRejected as exc:
                counts["skipped"] += 1
                record_errors.append(
                    WarningError(
                        code="record_rejected",
                        message=str(exc),
                        source_record_id=record.source_record_id,
                    )
                )
                continue
            except Exception as exc:
                # A database or constraint failure is isolated to this record;
                # no provider payload or credential is logged (C-10).
                counts["skipped"] += 1
                record_errors.append(
                    WarningError(
                        code="record_rejected",
                        message=type(exc).__name__,
                        source_record_id=record.source_record_id,
                    )
                )
                logger.warning(
                    "warning_record_rejected",
                    extra={
                        "event": "warning_record_rejected",
                        "error_type": type(exc).__name__,
                    },
                )
                continue

            if geometry_error is not None:
                record_errors.append(
                    WarningError(
                        code=geometry_error.code,
                        message=geometry_error.message,
                        source_record_id=record.source_record_id,
                    )
                )

            if result is WarningChangeType.CREATED:
                counts["created"] += 1
            elif result is WarningChangeType.UPDATED:
                counts["updated"] += 1
            elif result is WarningChangeType.CANCELLED:
                counts["cancelled"] += 1
            elif result is WarningChangeType.EXPIRED:
                counts["expired"] += 1
            else:
                counts["unchanged"] += 1

        if discarded_geometry:
            batch_errors.append(
                WarningError(
                    code=discarded_geometry[0],
                    message=(
                        "provider geometry was not usable area geometry; "
                        "the warning is stored without geometry (PARTIAL)"
                    ),
                )
            )
        if invalid_region_codes:
            # A broken operational polygon is a configuration defect, not a
            # provider failure: keep the warning, mark the run PARTIAL and name
            # the skipped region codes so /admin/integrations health shows it.
            codes = ", ".join(sorted(invalid_region_codes))
            batch_errors.append(
                WarningError(
                    code="REGION_GEOMETRY_INVALID",
                    message=(
                        f"region geometry is invalid or not SRID 4326 and was skipped: {codes}"
                    ),
                )
            )
        persisted = (
            counts["created"]
            + counts["updated"]
            + counts["unchanged"]
            + counts["cancelled"]
            + counts["expired"]
        )
        status = _resolve_run_status(
            batch.health,
            persisted=persisted,
            record_errors=len(record_errors),
            batch_errors=len(batch_errors),
        )
        all_errors = [*batch_errors, *record_errors]
        # A coverage gap or stale feed is a health state, not a transport
        # failure: keep the health-derived code so the read model can render
        # UNKNOWN/STALE instead of FAILED (specs/07 §5.4, C-09).
        if batch.health in (FeedHealth.UNKNOWN, FeedHealth.STALE):
            error_code = _health_error_code(batch.health)
        elif all_errors:
            error_code = all_errors[0].code
        else:
            error_code = _health_error_code(batch.health)
        if error_code is None and batch.not_modified:
            # 304 Not Modified: no payload, but the feed is unchanged and fresh.
            # Recorded so health does not read an empty batch as "no data".
            error_code = "not_modified"
        error_detail = _format_errors(all_errors)

        _finalize_run(
            session,
            run_id,
            status=status,
            records_in=records_in,
            records_upserted=persisted,
            error_code=error_code,
            error_detail=error_detail,
            finished_at=started_at,
        )
    except Exception as exc:
        logger.error(
            "warning_ingest_failed",
            extra={
                "event": "warning_ingest_failed",
                "error_type": type(exc).__name__,
            },
        )
        with contextlib.suppress(Exception):
            session.rollback()
        _finalize_run(
            session,
            run_id,
            status=IngestionStatus.FAILED,
            records_in=records_in,
            records_upserted=0,
            error_code="db_error",
            error_detail=type(exc).__name__,
            finished_at=started_at,
        )
        return WarningIngestOutcome(
            run_id=run_id,
            provider=provider,
            mode=batch_mode.value,
            status=IngestionStatus.FAILED,
            health=batch.health,
            fetched_at=started_at,
            records_in=records_in,
            skipped=counts["skipped"],
            error_code="db_error",
            error_detail=type(exc).__name__,
            errors=(type(exc).__name__,),
        )

    return WarningIngestOutcome(
        run_id=run_id,
        provider=provider,
        mode=batch_mode.value,
        status=status,
        health=batch.health,
        fetched_at=started_at,
        records_in=records_in,
        created=counts["created"],
        updated=counts["updated"],
        unchanged=counts["unchanged"],
        cancelled=counts["cancelled"],
        expired=counts["expired"],
        skipped=counts["skipped"],
        records_upserted=(
            counts["created"]
            + counts["updated"]
            + counts["unchanged"]
            + counts["cancelled"]
            + counts["expired"]
        ),
        error_code=error_code,
        error_detail=error_detail,
        errors=tuple(f"{error.code}: {error.message}" for error in all_errors),
    )


def _resolve_region_id(
    session: Session,
    region_code: str | None,
    db_mode: DbMode,
) -> uuid.UUID | None:
    if region_code is None:
        return None
    if not isinstance(region_code, str) or not region_code.strip():
        raise ValueError("region_code must be a non-empty string")
    return session.scalar(
        select(Region.id).where(
            Region.code == region_code,
            Region.mode == db_mode,
        )
    )


# ---------------------------------------------------------------------------
# Provider-driven ingestion (no scheduler here; T1-06 owns the loop)
# ---------------------------------------------------------------------------


async def _fetch_batch(
    provider: WarningProvider,
    region_code: str,
    mode: Mode,
    *,
    now: datetime | None,
) -> WarningBatch:
    try:
        return await provider.fetch(region_code, mode)
    except Exception as exc:
        return WarningBatch(
            records=(),
            partial=False,
            errors=(
                WarningError(
                    code="fetch_error",
                    message=type(exc).__name__,
                ),
            ),
            fetched_at=_utc_now(now),
            source=getattr(provider, "PROVIDER_ID", "unknown"),
            health=FeedHealth.FAILED,
            mode=mode,
        )


async def _aclose_provider(provider: WarningProvider) -> None:
    close = getattr(provider, "aclose", None)
    if close is None:
        return
    with contextlib.suppress(Exception):
        await close()


async def ingest_warning_feed_async(
    session: Session,
    provider: WarningProvider,
    region_code: str,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime | None = None,
    close_provider: bool = False,
) -> WarningIngestOutcome:
    """Fetch one provider feed asynchronously, then persist it.

    Provider failures become a ``FAILED`` batch/run rather than an exception;
    last-good rows are retained (AC-08).
    """

    resolved_mode = coerce_mode(mode)
    try:
        batch = await _fetch_batch(provider, region_code, resolved_mode, now=now)
    finally:
        if close_provider:
            await _aclose_provider(provider)
    return ingest_warning_batch(
        session,
        batch,
        region_code=region_code,
        mode=resolved_mode,
        now=now,
    )


def ingest_warning_feed(
    session: Session,
    provider: WarningProvider,
    region_code: str,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime | None = None,
    close_provider: bool = False,
) -> WarningIngestOutcome:
    """Synchronous wrapper used by the worker process (T1-06)."""

    return asyncio.run(
        ingest_warning_feed_async(
            session,
            provider,
            region_code,
            mode=mode,
            now=now,
            close_provider=close_provider,
        )
    )


# ---------------------------------------------------------------------------
# Expiry sweep
# ---------------------------------------------------------------------------


def sweep_expired_warnings(
    session: Session,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime,
    limit: int = DEFAULT_SWEEP_LIMIT,
    commit: bool = True,
) -> ExpirySweepOutcome:
    """Materialize ``EXPIRED`` for due warnings; idempotent and bounded.

    Only ``ACTIVE``/``UPDATED`` rows with a known ``valid_to <= now`` are
    considered, so a warning with an unknown expiry is never expired by
    assumption (C-09).  Each row gets one version and one audit entry; rows are
    locked ``SKIP LOCKED`` to keep concurrent sweeps from double-processing.
    """

    if limit < 1 or limit > MAX_SWEEP_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_SWEEP_LIMIT}")
    evaluated_at = _utc_now(now)
    resolved_mode = coerce_mode(mode)
    db_mode = DbMode(resolved_mode.value)

    due_filter = (
        WeatherAlert.mode == db_mode,
        WeatherAlert.status.in_((WarningStatus.ACTIVE, WarningStatus.UPDATED)),
        WeatherAlert.valid_to.is_not(None),
        WeatherAlert.valid_to <= evaluated_at,
    )

    statement = (
        select(WeatherAlert)
        .where(*due_filter)
        .order_by(WeatherAlert.valid_to.asc(), WeatherAlert.id.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )

    request_id = f"warnings-expiry:{evaluated_at.strftime('%Y%m%dT%H%M%SZ')}"
    alert_ids: list[uuid.UUID] = []
    expired_regions: set[uuid.UUID] = set()
    try:
        alerts = list(session.scalars(statement))
        for alert in alerts:
            before = _audit_payload(alert)
            alert.status = WarningStatus.EXPIRED
            session.flush()
            version_no = _next_version_no(session, alert.id, db_mode)
            _add_version(
                session,
                alert,
                version_no=version_no,
                change_type=WarningChangeType.EXPIRED,
                changed_fields=("status",),
                fetched_at=evaluated_at,
                run_id=None,
                mode=db_mode,
            )
            _add_audit(
                session,
                alert,
                action=_AUDIT_ACTIONS[WarningChangeType.EXPIRED],
                before=before,
                after=_audit_payload(alert),
                request_id=request_id,
                mode=db_mode,
            )
            alert_ids.append(alert.id)
            if alert.region_id is not None:
                expired_regions.add(alert.region_id)

        # A region losing warnings to expiry is a data-health event: emit
        # STALE_DATA once per user/region/UTC day (ADR-0014 §5.2). The emitter's
        # dedup key collapses repeated sweeps on the same day.
        for region_id in sorted(expired_regions, key=str):
            emit_stale_data(
                session,
                mode=db_mode,
                region_id=region_id,
                now=evaluated_at,
            )

        remaining = session.scalar(select(func.count(WeatherAlert.id)).where(*due_filter))
        has_more = bool(remaining)
        if commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        session.rollback()
        raise

    return ExpirySweepOutcome(
        mode=resolved_mode.value,
        evaluated_at=evaluated_at,
        processed=len(alert_ids),
        has_more=has_more,
        alert_ids=tuple(alert_ids),
    )


__all__ = [
    "DEFAULT_SWEEP_LIMIT",
    "MAX_SWEEP_LIMIT",
    "WarningRecordRejected",
    "business_key",
    "dedupe_warning_records",
    "ingest_warning_batch",
    "ingest_warning_feed",
    "ingest_warning_feed_async",
    "sweep_expired_warnings",
]
