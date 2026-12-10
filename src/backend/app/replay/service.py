"""REPLAY reset service and scenario clock (P1-16, BR-10, AC-17).

Isolation contract
------------------
Every delete is scoped to ``mode = REPLAY``. No statement in this module can
match a ``LIVE`` row, so a reset cannot erase or mutate live data (BR-10).
``TimberSpecies`` and ``RegulatoryRestriction`` carry no ``mode`` column because
the catalogue is shared reference data; a REPLAY reset never deletes or updates
them (it is insert-if-absent only). ``SpeciesDistribution`` is region-scoped and
is deleted only by its deterministic REPLAY seed ids, never by a broad predicate.

Ordering
--------
Scenario rows are removed before the seeded reference rows they reference,
because those foreign keys are ``RESTRICT`` (an alert cites a threshold, a case
cites a region, a forecast cites a point and an ingestion run). The delete order
below is the FK-safe order; running a second reset on an already-empty namespace
is a no-op and then produces the same deterministic seed state again.

The service flushes but never commits: the route (or the caller) owns the
transaction so the deletes, the re-seed and the ``replay.reset`` audit row
commit together (NFR-02).

Sanctioned exceptions
---------------------
``rule_thresholds`` and ``priority_weight_versions`` are append-only in LIVE and
through the API. There are two REPLAY-only exceptions here, plus the
pre-existing LIVE seed-reset exemption for those same two tables (ADR-0010 §3,
ADR-0014 §7):

1. **REPLAY scenario rows, including audit.** A reset clears the replay
   namespace so the scenario reruns deterministically. ``SCENARIO_DELETE_ORDER``
   scopes every table to ``mode = REPLAY`` (or, for the two parent-scoped
   association tables, to REPLAY opportunity ids). This includes REPLAY
   ``audit_logs`` and ``notifications``; LIVE audit history is never matched.
2. **REPLAY versioned seed purge.** A deterministic replay reset must clear the
   REPLAY history it created before re-seeding.
   :func:`replay_versioned_purge_statements` carries an explicit
   ``mode == REPLAY`` predicate, is executed only by :func:`reset_replay`, and
   the reset is audit-logged as ``replay.reset``. No other module — and no LIVE
   code path — may call it, and the append-only guard test inspects the exact
   predicate and the only builder call sites.

The pre-existing LIVE seed-reset exemption stays in
``app/rules/seed.py`` / ``app/priority/seed.py`` and is unchanged by this
module. Everything else here is read-only with respect to LIVE rows.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.cases.reference import restart_sequence
from app.core.context import get_request_id
from app.core.errors import AppError, Forbidden
from app.core.settings import Settings, get_settings
from app.models.cases import (
    AcquisitionOpportunity,
    CaseNote,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
    Document,
    OpportunityAlert,
)
from app.models.enums import ActorType, Mode
from app.models.priority import PriorityWeightVersion
from app.models.rules import RuleThreshold
from app.models.stockpile import StockpileMovement
from app.models.system import AuditLog, Notification
from app.models.weather import IngestionRun, WarningVersion, WeatherAlert, WeatherForecast
from app.seed.loader import default_seed_fixtures_dir, load_seed, reset_seed

logger = logging.getLogger(__name__)

#: ``409 REPLAY_DISABLED`` code used when the process is not in replay mode.
REPLAY_DISABLED = "REPLAY_DISABLED"

#: REPLAY scenario tables in FK-safe delete order. Most carry a ``mode`` column;
#: ``opportunity_alerts`` is a parent-scoped association table and is deleted
#: through the REPLAY opportunity ids instead.
#: ``case_species_lines`` / ``case_notes`` are deleted before their case because
#: the FKs are RESTRICT.
#: ``stockpile_movements`` is both scenario data (a demo consumption) and a
#: deterministic seed row; a REPLAY reset clears every REPLAY movement first so
#: the ``RESTRICT`` stockpile delete in ``reset_seed`` cannot be blocked, then
#: ``load_seed`` re-seeds the demo ledger (D-89/D-90).
SCENARIO_DELETE_ORDER: tuple[tuple[str, Any], ...] = (
    ("opportunity_alerts", OpportunityAlert),
    ("communications", Communication),
    ("case_notes", CaseNote),
    ("documents", Document),
    ("compliance_reviews", ComplianceReview),
    ("case_species_lines", CaseSpeciesLine),
    ("acquisition_opportunities", AcquisitionOpportunity),
    ("stockpile_movements", StockpileMovement),
    ("warning_versions", WarningVersion),
    ("weather_alerts", WeatherAlert),
    ("weather_forecasts", WeatherForecast),
    ("ingestion_runs", IngestionRun),
    ("notifications", Notification),
    ("audit_logs", AuditLog),
)

#: REPLAY versioned seed rows. These are append-only everywhere else; replay
#: reset is the second sanctioned exception and deletes only REPLAY rows.
REPLAY_VERSIONED_PURGE_TABLES: tuple[tuple[str, Any], ...] = (
    ("rule_thresholds", RuleThreshold),
    ("priority_weight_versions", PriorityWeightVersion),
)

#: Mode-bearing tables a reset deliberately does **not** delete in
#: ``SCENARIO_DELETE_ORDER``. They are re-seeded (not cleared) by
#: ``reset_seed(mode=REPLAY)`` using deterministic ids, so the coverage test
#: treats them as handled. A future mode-bearing table must be added to one of
#: the three sets or the coverage test fails.
NON_SCENARIO_MODE_TABLES: dict[str, str] = {
    "regions": "re-seeded by reset_seed(mode=REPLAY) under deterministic ids",
    "contractors": "re-seeded by reset_seed(mode=REPLAY) under deterministic ids",
    "species_stockpiles": "re-seeded by reset_seed(mode=REPLAY) under deterministic ids",
}

#: Upper bound mirrors ``audit_logs.request_id`` (``varchar(128)``).
_REQUEST_ID_MAX = 128


@dataclass(frozen=True, slots=True)
class ReplayResetResult:
    """Counts, clock and post-commit purge target from one replay reset."""

    deleted: dict[str, int]
    seeded: dict[str, int]
    scenario_now: datetime
    replay_documents_path: Path

    @property
    def total_deleted(self) -> int:
        return sum(self.deleted.values())

    @property
    def total_seeded(self) -> int:
        return sum(self.seeded.values())


def _utc_clock(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("the replay scenario clock must be timezone-aware UTC")
    return value.astimezone(UTC)


def scenario_clock(settings: Settings | None = None) -> datetime:
    """Return the single REPLAY clock, never a wall-clock fallback.

    ``Settings`` already refuses ``replay_mode`` without ``replay_now``; this
    helper is the accessor the replay scenario runner/tests and the workflow
    routes use for ``as_of``, so the value has exactly one origin (C-04, AC-17).

    A missing clock is ``409 REPLAY_DISABLED`` (the same code
    ``POST /replay/reset`` returns), not ``503``: replay is a deliberately
    disabled feature gate configured by the operator, which the caller can see
    and act on, not a transient dependency outage that would suggest a retry.
    """

    resolved = settings or get_settings()
    if resolved.replay_now is None:
        raise AppError(
            "Replay is disabled: REPLAY_NOW is not configured",
            code=REPLAY_DISABLED,
            status_code=409,
        )
    return _utc_clock(resolved.replay_now)


def _request_id() -> str:
    return (get_request_id() or "-")[:_REQUEST_ID_MAX]


def replay_scenario_delete_statements() -> tuple[tuple[str, Any, Any], ...]:
    """Return the REPLAY-scoped ``DELETE`` statements in FK-safe order.

    Every statement is provably namespace-safe: mode-bearing tables use
    ``mode == REPLAY``, and the parent-scoped association table uses a
    subquery over REPLAY ``acquisition_opportunities``. The guard test inspects
    these statements so a future edit cannot turn one into a LIVE-capable delete.
    """

    replay_opportunities = select(AcquisitionOpportunity.id).where(
        AcquisitionOpportunity.mode == Mode.REPLAY
    )
    statements: list[tuple[str, Any, Any]] = []
    for key, model in SCENARIO_DELETE_ORDER:
        if model is OpportunityAlert:
            statement = delete(model).where(model.opportunity_id.in_(replay_opportunities))
        else:
            statement = delete(model).where(model.mode == Mode.REPLAY)
        statements.append((key, model, statement))
    return tuple(statements)


def _delete_replay_scenarios(session: Session) -> dict[str, int]:
    """Delete every REPLAY scenario row in FK-safe order (LIVE never matches)."""

    counts: dict[str, int] = {}
    for key, _model, statement in replay_scenario_delete_statements():
        result = session.execute(statement)
        counts[key] = max(result.rowcount or 0, 0)
    return counts


def _replay_documents_dir(storage_path: str | Path | None) -> Path:
    root = Path(storage_path) if storage_path is not None else Path(get_settings().storage_path)
    return root / "documents" / Mode.REPLAY.value


def remove_replay_document_files(
    replay_documents_path: str | Path | None = None,
) -> bool:
    """Best-effort removal of the private REPLAY evidence tree (C-18).

    ``replay_documents_path`` is the tree returned by :func:`reset_replay`
    (``STORAGE_PATH/documents/REPLAY``); when omitted it is derived from the
    current settings. Call this **after the reset transaction commits**: the
    REPLAY ``documents`` rows are already gone, and removing the subtree leaves
    LIVE and unrelated files untouched; a missing directory is a no-op.

    Root-level ``.part`` temp files created by :mod:`app.storage.evidence` are
    *not* touched: their names are not mode-scoped, so they cannot be tied to
    REPLAY without risking a concurrent LIVE upload.

    A file-delete error is logged and swallowed: a committed database reset must
    not be undone by a filesystem error. Returns ``True`` only when a tree was
    actually removed.
    """

    root = (
        Path(replay_documents_path)
        if replay_documents_path is not None
        else _replay_documents_dir(None)
    )
    try:
        if not root.exists():
            return False
        shutil.rmtree(root)
    except OSError as exc:
        logger.warning(
            "replay_document_cleanup_failed",
            extra={
                "event": "replay_document_cleanup_failed",
                "error_type": type(exc).__name__,
            },
        )
        return False
    return True


def replay_versioned_purge_statements() -> tuple[tuple[str, Any, Any], ...]:
    """Return the REPLAY-only ``DELETE`` statements for versioned seed rows.

    This is the second of the two REPLAY-only exceptions to the append-only
    rule for ``rule_thresholds`` and ``priority_weight_versions`` (the first is
    the REPLAY scenario/audit purge). It is in addition to the pre-existing LIVE
    seed-reset exemption in ``app/rules/seed.py`` / ``app/priority/seed.py``
    (ADR-0010 §3, ADR-0014 §7). A deterministic replay reset must clear the
    REPLAY history it created before re-seeding, while the API and the LIVE
    namespace can never rewrite it. Each statement carries exactly one explicit
    ``mode == REPLAY`` predicate; the append-only guard test compares it to a
    freshly built expected statement and proves that no other ``delete()`` of
    these models exists. The builder is public only so that guard test can
    inspect the predicate without executing a delete.
    """

    # Written explicitly rather than looped over REPLAY_VERSIONED_PURGE_TABLES so
    # the append-only AST guard can see `delete(RuleThreshold)` /
    # `delete(PriorityWeightVersion)` in this one function and nowhere else.
    return (
        (
            "rule_thresholds",
            RuleThreshold,
            delete(RuleThreshold).where(RuleThreshold.mode == Mode.REPLAY),
        ),
        (
            "priority_weight_versions",
            PriorityWeightVersion,
            delete(PriorityWeightVersion).where(PriorityWeightVersion.mode == Mode.REPLAY),
        ),
    )


def _purge_replay_versioned_seed_rows(session: Session) -> dict[str, int]:
    """Execute the sanctioned REPLAY-only versioned purge (called by reset only)."""

    counts: dict[str, int] = {}
    for key, _model, statement in replay_versioned_purge_statements():
        result = session.execute(statement)
        counts[key] = max(result.rowcount or 0, 0)
    return counts


def _audit(
    session: Session,
    *,
    actor: CurrentUser,
    deleted: dict[str, int],
    seeded: dict[str, int],
    scenario_now: datetime,
) -> None:
    """Append exactly one safe ``replay.reset`` audit row (BR-09, BR-10)."""

    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="replay.reset",
            entity_type="replay",
            entity_id=None,
            before=None,
            after={
                "mode": Mode.REPLAY.value,
                "scenario_now": scenario_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "deleted": dict(deleted),
                "seeded": dict(seeded),
            },
            request_id=_request_id(),
            mode=Mode.REPLAY,
            # The reset is stamped with the scenario clock it re-seeds, never
            # the database wall clock (AC-17, D-50).
            created_at=scenario_now,
        )
    )


def reset_replay(
    session: Session,
    *,
    actor: CurrentUser,
    mode: Mode | str,
    fixtures_dir: str | Path | None = None,
    scenario_now: datetime | None = None,
    storage_path: str | Path | None = None,
) -> ReplayResetResult:
    """Reset the REPLAY namespace and re-seed it at the scenario clock.

    Only ``REPLAY`` rows are deleted and created; ``LIVE`` rows and shared
    catalogue rows outside the REPLAY seed ids are untouched (BR-10). The
    function is idempotent: a second run against the same fixtures produces the
    same deterministic seed ids and no duplicate scenario rows.

    ``mode`` must be ``REPLAY``. A non-admin actor is rejected here as well as
    at the route, because authorization is always server-side (NFR-03).
    ``storage_path`` defaults to ``Settings.storage_path``; the result carries
    the REPLAY evidence tree path so the caller can purge files **after**
    committing the database transaction (a later commit failure must not lose
    bytes for rows that roll back).
    """

    if not actor.has_role("admin"):
        raise Forbidden("Only an administrator may reset the replay scenario")

    resolved_mode = mode if isinstance(mode, Mode) else Mode(mode)
    if resolved_mode is not Mode.REPLAY:
        raise AppError(
            "Replay reset is only available in REPLAY mode",
            code=REPLAY_DISABLED,
            status_code=409,
        )

    clock = scenario_now if scenario_now is not None else get_settings().replay_now
    if clock is None:
        raise AppError(
            "Replay is disabled: REPLAY_NOW is not configured",
            code=REPLAY_DISABLED,
            status_code=409,
        )
    resolved_clock = _utc_clock(clock)

    resolved_dir = Path(fixtures_dir) if fixtures_dir is not None else default_seed_fixtures_dir()

    # 1. Remove the REPLAY scenario rows (forecasts/alerts/cases/audit/...), the
    #    REPLAY versioned seed history (one of the two REPLAY-only exceptions;
    #    scoped to mode REPLAY), then the deterministic dataset rows.
    deleted = _delete_replay_scenarios(session)
    # D-81: a reset restarts the REPLAY reference counter so a reset + re-seed
    # numbers the synthetic cases identically. Transactional with the purge.
    restart_sequence(session, Mode.REPLAY)
    # The document rows are gone, but the private files are purged by the caller
    # only after this transaction commits (see routes.reset_replay_scenario).
    replay_documents_path = _replay_documents_dir(storage_path)
    deleted.update(_purge_replay_versioned_seed_rows(session))
    reset_result = reset_seed(session, fixtures_dir=resolved_dir, mode=Mode.REPLAY)
    # Accumulate rather than overwrite: a table can appear in both the scenario
    # purge and the deterministic reset (``stockpile_movements``), and the audit
    # row should report the true deleted total.
    for key, value in reset_result.counts.items():
        deleted[key] = deleted.get(key, 0) + value

    # 2. Re-seed the same dataset in the REPLAY namespace at the scenario clock.
    seeded_result = load_seed(session, fixtures_dir=resolved_dir, mode=Mode.REPLAY)

    # 3. One audit row records the reset and its clock (no secrets, no bodies).
    _audit(
        session,
        actor=actor,
        deleted=deleted,
        seeded=seeded_result.counts,
        scenario_now=resolved_clock,
    )
    session.flush()

    result = ReplayResetResult(
        deleted=deleted,
        seeded=seeded_result.counts,
        scenario_now=resolved_clock,
        replay_documents_path=replay_documents_path,
    )
    logger.info(
        "replay_reset",
        extra={
            "event": "replay_reset",
            "status": Mode.REPLAY.value,
            "deleted": result.total_deleted,
            "seeded": result.total_seeded,
            "scenario_now": resolved_clock.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
    )
    return result


__all__ = [
    "NON_SCENARIO_MODE_TABLES",
    "REPLAY_DISABLED",
    "REPLAY_VERSIONED_PURGE_TABLES",
    "SCENARIO_DELETE_ORDER",
    "ReplayResetResult",
    "remove_replay_document_files",
    "replay_scenario_delete_statements",
    "replay_versioned_purge_statements",
    "reset_replay",
    "scenario_clock",
]
