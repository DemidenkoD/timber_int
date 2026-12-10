"""Admin priority-weight read/append service (P1-15, ADR-0014 §3).

The only mutation is an insert of ``version + 1``: no update, no delete.  A
``REPLAY`` target is refused (seed-owned), ``effective_from`` must not precede
the latest version, and the four weights must sum to ``1.0 ± 0.001``.  Every
accepted edit writes exactly one ``USER`` ``priority_weights.created`` audit row
in the same transaction (NFR-02).

Existing cases are never rescored: the new version applies to cases scored
afterwards (ADR-0014 §3.1, R-01).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.core.context import get_request_id
from app.core.errors import AppError, Conflict
from app.models.enums import ActorType, Mode
from app.models.system import AuditLog

from .models import PriorityWeightRow, priority_weight_versions
from .schemas import (
    PriorityWeights,
    PriorityWeightsState,
    PriorityWeightsUpdate,
    PriorityWeightsVersion,
)
from .weights import (
    DEFAULT_WEIGHTS,
    Weights,
    active_row,
    list_versions,
    resolve_weights,
    utc_instant,
)

_SUM_TOLERANCE = Decimal("0.001")


def request_id() -> str:
    return get_request_id() or "-"


def _weights_payload(weights: Weights) -> PriorityWeights:
    return PriorityWeights(**weights.as_mapping())


def _row_weights(row: PriorityWeightRow) -> PriorityWeights:
    return PriorityWeights(
        severity=float(row.severity),
        urgency=float(row.urgency),
        stock_gap=float(row.stock_gap),
        freshness=float(row.freshness),
        sum=float(row.severity + row.urgency + row.stock_gap + row.freshness),
    )


def _version_out(row: PriorityWeightRow, *, active: bool) -> PriorityWeightsVersion:
    return PriorityWeightsVersion(
        id=row.id,
        mode=row.mode,
        version=row.version,
        weights=_row_weights(row),
        effective_from=row.effective_from,
        created_by=row.created_by,
        created_at=row.created_at,
        note=row.note,
        active=active,
    )


def get_state(session: Session, *, mode: Mode, as_of: datetime) -> PriorityWeightsState:
    """Effective version plus the append-only history, newest first."""

    active = resolve_weights(session, mode=mode, as_of=as_of)
    active_row_id = None
    if active.source == "TABLE":
        row = active_row(session, mode=mode, as_of=as_of)
        active_row_id = row.id if row is not None else None

    versions = [
        _version_out(row, active=row.id == active_row_id)
        for row in list_versions(session, mode=mode)
    ]
    active_version = next((version for version in versions if version.active), None)
    return PriorityWeightsState(
        mode=mode,
        active=active_version,
        versions=versions,
        default_weights=_weights_payload(DEFAULT_WEIGHTS),
    )


def _latest_locked(session: Session, *, mode: Mode) -> PriorityWeightRow | None:
    statement = (
        select(priority_weight_versions)
        .where(priority_weight_versions.c.mode == mode)
        .order_by(priority_weight_versions.c.version.desc())
        .limit(1)
        .with_for_update()
    )
    row = session.execute(statement).mappings().first()
    return PriorityWeightRow.from_mapping(row) if row is not None else None


def _validate_weights(payload: PriorityWeightsUpdate) -> dict[str, Decimal]:
    values = {
        "severity_weight": payload.weights.severity,
        "urgency_weight": payload.weights.urgency,
        "stock_gap_weight": payload.weights.stock_gap,
        "freshness_weight": payload.weights.freshness,
    }
    for name, value in values.items():
        if value < 0 or value > 1:
            raise AppError(
                f"{name} must be between 0 and 1",
                code="VALIDATION_ERROR",
                status_code=422,
            )
        if value.as_tuple().exponent < -3:
            raise AppError(
                f"{name} must not be finer than 0.001",
                code="VALIDATION_ERROR",
                status_code=422,
            )
    total = sum(values.values(), Decimal("0"))
    if abs(total - Decimal("1")) > _SUM_TOLERANCE:
        raise AppError(
            "The four priority weights must sum to 1.0 within ±0.001",
            code="WEIGHTS_SUM_OUT_OF_TOLERANCE",
            status_code=422,
        )
    return values


def create_version(
    session: Session,
    user: CurrentUser,
    payload: PriorityWeightsUpdate,
    *,
    mode: Mode,
    now: datetime,
) -> PriorityWeightsVersion:
    """Append the next weight version, audit it once and return the new row."""

    if mode is not Mode.LIVE:
        raise AppError(
            "REPLAY priority weights are seed-owned and cannot be edited through the API",
            code="REPLAY_CONFIG_IMMUTABLE",
            status_code=409,
        )

    values = _validate_weights(payload)
    effective_from = utc_instant(
        payload.effective_from if payload.effective_from is not None else now,
        field="effective_from",
    )

    latest = _latest_locked(session, mode=mode)
    if latest is not None and effective_from < latest.effective_from:
        raise AppError(
            "effective_from must not precede the latest version's effective_from",
            code="EFFECTIVE_FROM_NOT_MONOTONIC",
            status_code=409,
        )

    version = (latest.version + 1) if latest is not None else 1
    # Audit ``before`` is the row in force *now* (same resolution as scoring),
    # not the numerically latest row: a future-dated version is not active yet.
    previous_active = active_row(session, mode=mode, as_of=utc_instant(now))
    row_id = uuid.uuid4()
    statement = (
        priority_weight_versions.insert()
        .values(
            id=row_id,
            mode=mode,
            version=version,
            severity_weight=values["severity_weight"],
            urgency_weight=values["urgency_weight"],
            stock_gap_weight=values["stock_gap_weight"],
            freshness_weight=values["freshness_weight"],
            effective_from=effective_from,
            created_by=user.id,
            note=payload.note,
        )
        .returning(priority_weight_versions)
    )
    try:
        inserted = session.execute(statement).mappings().one()
        row = PriorityWeightRow.from_mapping(inserted)
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict(
            "Priority weight version conflict; another edit inserted the same version"
        ) from exc

    before: dict[str, Any] | None
    if previous_active is None:
        before = None
    else:
        before = {
            "weights_version": previous_active.version,
            "weights": _row_weights(previous_active).model_dump(mode="json"),
            "effective_from": previous_active.effective_from.isoformat(),
        }
    after = {
        "version": row.version,
        "weights": _row_weights(row).model_dump(mode="json"),
        "effective_from": effective_from.isoformat(),
        "note": payload.note,
    }
    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action="priority_weights.created",
            entity_type="PriorityWeightVersion",
            entity_id=row.id,
            before=before,
            after=after,
            request_id=request_id()[:128],
            mode=mode,
        )
    )
    session.commit()
    return _version_out(row, active=effective_from <= utc_instant(now))


__all__ = ["create_version", "get_state", "request_id"]
