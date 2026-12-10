"""Idempotent LIVE seed loader and deterministic reset (T1-03).

``load_seed`` upserts the checked-in dataset by its deterministic UUIDs inside
the caller's transaction. It never commits, never calls the network and never
touches a row that does not belong to the seed dataset. ``reset_seed`` deletes
only rows whose ids are derived from the same fixtures, so unrelated LIVE data
is preserved.

Typical use::

    python -m app.seed load
    python -m app.seed load --reset
    python -m app.seed reset
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models import (
    CaseSpeciesLine,
    Contractor,
    ContractorCapability,
    ContractorRegion,
    MonitoringPoint,
    Region,
    RegulatoryRestriction,
    RuleThreshold,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.enums import Mode
from app.seed.dataset import SeedDataError, SeedDataset, load_dataset
from app.seed.ids import (
    SEED_MODE,
    contractor_capability_seed_id,
    contractor_region_seed_id,
    contractor_seed_id,
    distribution_seed_id,
    monitoring_point_seed_id,
    region_seed_id,
    restriction_seed_id,
    species_seed_id,
)
from app.seed.replay_cases import (
    REPLAY_CASES_FILE,
    delete_seeded_replay_cases,
    replay_cases_fixtures_dir,
)

logger = logging.getLogger(__name__)

SEED_FIXTURE_DIR_ENV = "SEED_FIXTURES_DIR"

RESET_ORDER: tuple[tuple[str, Any], ...] = (
    ("species_distributions", SpeciesDistribution),
    ("regulatory_restrictions", RegulatoryRestriction),
    ("contractor_capabilities", ContractorCapability),
    ("contractor_regions", ContractorRegion),
    # Not part of the deterministic dataset (no seed ids), but it carries
    # ``mode`` and references cases with RESTRICT, so it is part of the reset
    # order for parity with the REPLAY scenario delete (T1-30).
    ("case_species_lines", CaseSpeciesLine),
    ("monitoring_points", MonitoringPoint),
    ("contractors", Contractor),
    ("timber_species", TimberSpecies),
    ("regions", Region),
)


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Counts of rows processed by one load or reset."""

    action: str
    mode: Mode
    counts: dict[str, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def default_seed_fixtures_dir() -> Path:
    """Return the seed fixture directory independent of the process cwd.

    ``SEED_FIXTURES_DIR`` wins; otherwise the configured ``fixtures_dir`` is
    used when it exists, with an absolute repository-relative fallback.
    """

    override = os.environ.get(SEED_FIXTURE_DIR_ENV)
    if override:
        return Path(override).expanduser()

    try:
        configured = get_settings().fixtures_dir / "seed"
    except Exception:  # settings require env; fall back to the repository path
        configured = None
    if configured is not None and configured.is_dir():
        return configured

    # app/seed/loader.py -> app, backend, src, repository root.
    return Path(__file__).resolve().parents[4] / "src" / "fixtures" / "seed"


def _resolve_fixtures_dir(fixtures_dir: str | Path | None) -> Path:
    return Path(fixtures_dir) if fixtures_dir is not None else default_seed_fixtures_dir()


def _format_counts(counts: dict[str, int]) -> str:
    return " ".join(f"{key}={value}" for key, value in counts.items())


def _contractor_qualifications(contractor: Any, reviewed_at: Any) -> list[dict[str, Any]]:
    if not contractor.restricted_material_qualified:
        return []
    return [
        {
            "type": "RESTRICTED_MATERIAL",
            "verified": True,
            "verified_at": reviewed_at.isoformat(),
            "evidence_ref": (f"FICTIONAL-{contractor.seed_ref}-QUAL-RESTRICTED-MATERIAL"),
        }
    ]


def _upsert_dataset(session: Session, dataset: SeedDataset, *, mode: Mode = SEED_MODE) -> None:
    """Upsert the dataset into ``mode``.

    Region/contractor rows are mode-scoped and therefore cloned per mode.
    ``TimberSpecies`` and ``RegulatoryRestriction`` have no ``mode`` column: they
    are shared broad reference facts (``app/models/reference.py``), so both
    modes use the LIVE-derived ids. In REPLAY mode they are insert-if-absent
    only (``ON CONFLICT DO NOTHING``): a replay reset may not rewrite a
    LIVE-owned catalogue row edited through P1-07. A ``SpeciesDistribution`` is
    region-scoped, so it is cloned per mode with the REPLAY id while pointing at
    the shared species row.
    """

    catalogue_mode = SEED_MODE

    for region in dataset.regions:
        session.merge(
            Region(
                id=region_seed_id(region.code, mode=mode),
                mode=mode,
                code=region.code,
                short_code=region.short_code,
                name=region.name,
                level=region.level,
                geometry=WKTElement(region.geometry_wkt, srid=4326),
                timezone=region.timezone,
                active=region.active,
            )
        )
    # Flush parents before children: the models deliberately declare no ORM
    # relationships, so the unit of work cannot infer insert order from them.
    session.flush()

    for point in dataset.points:
        session.merge(
            MonitoringPoint(
                id=monitoring_point_seed_id(point.region_code, point.name, mode=mode),
                region_id=region_seed_id(point.region_code, mode=mode),
                name=point.name,
                lat=point.lat,
                lon=point.lon,
                timezone=point.timezone,
                active=point.active,
            )
        )

    for species in dataset.species:
        values = {
            "id": species_seed_id(species.scientific_name, mode=catalogue_mode),
            "code": species.code,
            "scientific_name": species.scientific_name,
            "common_names": list(species.common_names),
            "family": species.family,
            "description": species.description,
            "uses": list(species.uses),
            "cites_appendix": species.cites_appendix,
            "conservation_status": species.conservation_status,
            "source_refs": [dict(ref) for ref in species.source_refs],
            "last_reviewed_at": species.last_reviewed_at,
        }
        if mode is SEED_MODE:
            session.merge(TimberSpecies(**values))
        else:
            # Shared catalogue: REPLAY may only insert a missing row, never
            # update a LIVE-owned row edited through P1-07. ON CONFLICT on the
            # natural unique key also makes a concurrent seed race-safe.
            session.execute(
                pg_insert(TimberSpecies.__table__)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["scientific_name"])
            )
    session.flush()
    # Resolve the actual shared catalogue ids after insert-if-absent. Normally
    # these are the deterministic LIVE ids; reading them back also keeps the
    # FK correct if an existing row with the same natural key had another id.
    species_names = [species.scientific_name for species in dataset.species]
    species_id_map = {
        scientific_name: species_id
        for scientific_name, species_id in session.execute(
            select(TimberSpecies.scientific_name, TimberSpecies.id).where(
                TimberSpecies.scientific_name.in_(species_names)
            )
        ).all()
    }

    for distribution in dataset.distributions:
        session.merge(
            SpeciesDistribution(
                id=distribution_seed_id(
                    distribution.scientific_name, distribution.region_code, mode=mode
                ),
                species_id=species_id_map[distribution.scientific_name],
                region_id=region_seed_id(distribution.region_code, mode=mode),
                presence_status=distribution.presence_status,
                provenance=dict(distribution.provenance),
                # D-67/D-69 demo-curated broad reference profile.
                habitat=distribution.habitat,
                hazard_susceptibility=dict(distribution.hazard_susceptibility),
                salvage_suitability=distribution.salvage_suitability,
                last_reviewed_at=distribution.last_reviewed_at,
            )
        )

    for restriction in dataset.restrictions:
        values = {
            "id": restriction_seed_id(
                restriction.scientific_name,
                restriction.jurisdiction,
                restriction.restriction_type,
                mode=catalogue_mode,
            ),
            "species_id": species_id_map[restriction.scientific_name],
            "jurisdiction": restriction.jurisdiction,
            "restriction_type": restriction.restriction_type,
            "scope": restriction.scope,
            "source_url": restriction.source_url,
            "source_date": restriction.source_date,
            "reviewed_at": restriction.reviewed_at,
            "applicability_status": restriction.applicability_status,
        }
        if mode is SEED_MODE:
            session.merge(RegulatoryRestriction(**values))
        else:
            # There is no natural unique constraint on this table; the stable
            # REPLAY/LIVE id maps 1:1 to the (species, jurisdiction, type) seed
            # row, so conflict on the primary key is the insert-if-absent guard.
            session.execute(
                pg_insert(RegulatoryRestriction.__table__)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["id"])
            )

    for contractor in dataset.contractors:
        session.merge(
            Contractor(
                id=contractor_seed_id(contractor.name, mode=mode),
                mode=mode,
                name=contractor.name,
                legal_name=contractor.legal_name,
                country=contractor.country,
                languages=list(contractor.languages),
                approval_status=contractor.approval_status,
                qualifications=_contractor_qualifications(contractor, dataset.reviewed_at),
                cooperation_history=dict(contractor.cooperation_history),
                notes=contractor.notes,
                fictional=True,
            )
        )
    session.flush()

    for contractor in dataset.contractors:
        contractor_id = contractor_seed_id(contractor.name, mode=mode)
        session.merge(
            ContractorRegion(
                id=contractor_region_seed_id(contractor.name, contractor.region_code, mode=mode),
                contractor_id=contractor_id,
                region_id=region_seed_id(contractor.region_code, mode=mode),
                coverage_level=contractor.coverage_level,
            )
        )
        for capability in contractor.capabilities:
            session.merge(
                ContractorCapability(
                    id=contractor_capability_seed_id(contractor.name, capability, mode=mode),
                    contractor_id=contractor_id,
                    capability=capability,
                    verified=True,
                    verified_at=dataset.reviewed_at,
                    evidence_ref=(f"FICTIONAL-{contractor.seed_ref}-CAP-{capability}"),
                )
            )


def _seeded_ids(dataset: SeedDataset, *, mode: Mode = SEED_MODE) -> dict[str, list[uuid.UUID]]:
    """Deterministic ids deleted by :func:`reset_seed` for ``mode``.

    In REPLAY mode the shared catalogue (``TimberSpecies`` /
    ``RegulatoryRestriction``) is not deleted: it has no mode column and is
    reused by both namespaces. Only the REPLAY region/species-distribution rows
    and the other mode-scoped rows are removed.
    """

    if mode is SEED_MODE:
        shared_species = [
            species_seed_id(species.scientific_name, mode=SEED_MODE) for species in dataset.species
        ]
        shared_restrictions = [
            restriction_seed_id(
                restriction.scientific_name,
                restriction.jurisdiction,
                restriction.restriction_type,
                mode=SEED_MODE,
            )
            for restriction in dataset.restrictions
        ]
    else:
        # Shared catalogue rows must survive a REPLAY reset (they may be used
        # by LIVE too); an empty id list makes the delete a no-op.
        shared_species = []
        shared_restrictions = []

    return {
        "regions": [region_seed_id(region.code, mode=mode) for region in dataset.regions],
        "monitoring_points": [
            monitoring_point_seed_id(point.region_code, point.name, mode=mode)
            for point in dataset.points
        ],
        "timber_species": shared_species,
        "species_distributions": [
            distribution_seed_id(distribution.scientific_name, distribution.region_code, mode=mode)
            for distribution in dataset.distributions
        ],
        "regulatory_restrictions": shared_restrictions,
        "contractors": [
            contractor_seed_id(contractor.name, mode=mode) for contractor in dataset.contractors
        ],
        "contractor_regions": [
            contractor_region_seed_id(contractor.name, contractor.region_code, mode=mode)
            for contractor in dataset.contractors
        ],
        "contractor_capabilities": [
            contractor_capability_seed_id(contractor.name, capability, mode=mode)
            for contractor in dataset.contractors
            for capability in contractor.capabilities
        ],
        # Case species lines are created by the application, never by the seed
        # dataset, so there is no deterministic id set to delete. The key keeps
        # RESET_ORDER and the reset loop consistent; the REPLAY scenario path
        # deletes lines by ``mode = REPLAY`` before this runs.
        "case_species_lines": [],
    }


def _rules_fixtures_dir(seed_dir: Path) -> Path:
    """Rule fixtures live beside the seed fixtures (``../rules``)."""

    return seed_dir.parent / "rules"


def _seed_region_for_mode(session: Session, code: str, mode: Mode) -> Region | None:
    """Resolve a region code inside one mode (never across namespaces)."""

    return session.scalars(
        select(Region).where(Region.code == code, Region.mode == mode).order_by(Region.id)
    ).first()


def _threshold_classifications(rules_dir: Path) -> dict[tuple[str, str, str, int], tuple[str, str]]:
    """Read the explicit D-61 classification carried by the rule fixture.

    ``app.rules.seed`` owns metric/reference loading; the seed layer applies the
    hazard/tier columns here so the checked-in fixture states them explicitly
    instead of relying on the model defaults (``OTHER``/``ADVISORY``).
    """

    import json

    from app.models.enums import HazardClass, ImpactTier

    try:
        payload = json.loads((rules_dir / "thresholds.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - fixture is checked in
        raise SeedDataError(f"rule threshold fixture is not readable JSON: {exc}") from exc

    allowed_hazards = {item.value for item in HazardClass}
    allowed_tiers = {item.value for item in ImpactTier}
    classifications: dict[tuple[str, str, str, int], tuple[str, str]] = {}
    for raw in payload.get("records", []):
        if not isinstance(raw, dict):  # pragma: no cover - validated by rules.seed
            raise SeedDataError("every rule threshold record must be an object")
        try:
            key = (
                str(raw["mode"]),
                str(raw["region_code"]),
                str(raw["rule_id"]),
                int(raw.get("version", 1)),
            )
        except (KeyError, TypeError, ValueError) as exc:  # pragma: no cover
            raise SeedDataError("rule threshold record is missing its natural key") from exc
        hazard = str(raw.get("hazard_class", "")).upper()
        tier = str(raw.get("impact_tier", "")).upper()
        if hazard not in allowed_hazards:
            raise SeedDataError(
                f"rule {key[2]}: hazard_class must be explicit and one of "
                f"{sorted(allowed_hazards)}, got {hazard!r}"
            )
        if tier not in allowed_tiers:
            raise SeedDataError(
                f"rule {key[2]}: impact_tier must be explicit and one of "
                f"{sorted(allowed_tiers)}, got {tier!r}"
            )
        classifications[key] = (hazard, tier)
    return classifications


def _apply_threshold_classifications(session: Session, rules_dir: Path, *, mode: Mode) -> None:
    """Upsert the explicit hazard/tier on the seeded threshold rows.

    A LIVE seed delegates to the shared rules loader (which writes both
    namespaces, unchanged behaviour); a REPLAY seed writes only REPLAY rows.
    Re-merging the same deterministic row with its classification keeps the
    append-only table's seed exemption in this module without mutating an
    existing row through a bulk ``UPDATE``.
    """

    from app.models.enums import HazardClass, ImpactTier
    from app.rules.seed import load_records, threshold_seed_id

    classifications = _threshold_classifications(rules_dir)
    for record in load_records(rules_dir):
        if mode is not SEED_MODE and record.mode is not mode:
            continue
        key = (record.mode.value, record.region_code, record.rule_id, record.version)
        hazard, tier = classifications[key]
        region = _seed_region_for_mode(session, record.region_code, record.mode)
        if region is None:
            # Match app.rules.seed's LIVE-first fallback: a REPLAY row may point
            # at the LIVE region until the REPLAY clone exists, then be repointed.
            region = session.scalars(
                select(Region)
                .where(Region.code == record.region_code)
                .order_by(Region.mode, Region.id)
            ).first()
        if region is None:
            raise SeedDataError(f"unknown region {record.region_code!r} for rule {record.rule_id}")
        session.merge(
            RuleThreshold(
                id=threshold_seed_id(
                    record.mode, record.region_code, record.rule_id, record.version
                ),
                mode=record.mode,
                region_id=region.id,
                rule_id=record.rule_id,
                version=record.version,
                metric=record.metric,
                comparator=record.comparator,
                threshold_value=record.threshold_value,
                window_hours=record.window_hours,
                weather_codes=list(record.weather_codes),
                all_of_rule_ids=list(record.all_of_rule_ids),
                severity=record.severity,
                hazard_class=HazardClass(hazard),
                impact_tier=ImpactTier(tier),
                enabled=record.enabled,
                effective_from=record.effective_from,
                created_by=None,
                note=record.note,
            )
        )


def _load_rule_thresholds(session: Session, seed_dir: Path, *, mode: Mode = SEED_MODE) -> None:
    """Load ADR-0010 seed thresholds without changing the dataset counts.

    Skipped for a custom seed directory that has no sibling ``rules`` fixture,
    so the existing loader ``SeedResult.counts`` contract is preserved.

    The default LIVE path delegates to the shared loader exactly as before (it
    writes both namespaces, which is the established behaviour). A REPLAY seed
    loads only the REPLAY rows so seeding a replay scenario can never write or
    overwrite a LIVE threshold (BR-10).
    """

    rules_dir = _rules_fixtures_dir(seed_dir)
    if not (rules_dir / "thresholds.json").is_file():
        logger.info("rule threshold seed skipped: %s not found", rules_dir)
        return
    if mode is SEED_MODE:
        from app.rules.seed import load_rule_thresholds

        result = load_rule_thresholds(session, fixtures_dir=rules_dir)
        session.flush()
        _apply_threshold_classifications(session, rules_dir, mode=mode)
        logger.info(
            "rule threshold seed loaded rows=%d modes=%s",
            result.loaded,
            ",".join(item.value for item in result.modes),
        )
        return

    from app.rules.seed import load_records, threshold_seed_id

    loaded = 0
    for record in load_records(rules_dir):
        if record.mode is not mode:
            continue
        region = _seed_region_for_mode(session, record.region_code, mode)
        if region is None:
            raise SeedDataError(
                f"unknown {mode.value} region {record.region_code!r} for rule {record.rule_id}"
            )
        session.merge(
            RuleThreshold(
                id=threshold_seed_id(
                    record.mode, record.region_code, record.rule_id, record.version
                ),
                mode=record.mode,
                region_id=region.id,
                rule_id=record.rule_id,
                version=record.version,
                metric=record.metric,
                comparator=record.comparator,
                threshold_value=record.threshold_value,
                window_hours=record.window_hours,
                weather_codes=list(record.weather_codes),
                all_of_rule_ids=list(record.all_of_rule_ids),
                severity=record.severity,
                enabled=record.enabled,
                effective_from=record.effective_from,
                created_by=None,
                note=None,
            )
        )
        loaded += 1
    # Flush before the classification re-merge: session.merge cannot see a
    # still-pending row and would otherwise queue a duplicate primary key.
    session.flush()
    _apply_threshold_classifications(session, rules_dir, mode=mode)
    logger.info("rule threshold seed loaded rows=%d modes=%s", loaded, mode.value)


def _priority_fixtures_dir(seed_dir: Path) -> Path:
    """Priority weights live beside the seed fixtures (``../priority``)."""

    return seed_dir.parent / "priority"


def _load_priority_weights(session: Session, seed_dir: Path, *, mode: Mode = SEED_MODE) -> None:
    """Load the ADR-0014 version-1 weights without changing dataset counts.

    Mirrors the rule-threshold hook: skipped for a custom seed directory that
    has no sibling ``priority`` fixture, so the documented 188-row dataset
    contract is untouched. A REPLAY seed writes only REPLAY rows (BR-10).
    """

    priority_dir = _priority_fixtures_dir(seed_dir)
    if not (priority_dir / "weights.json").is_file():
        logger.info("priority weight seed skipped: %s not found", priority_dir)
        return
    if mode is SEED_MODE:
        from app.priority.seed import load_priority_weights

        result = load_priority_weights(session, fixtures_dir=priority_dir)
        logger.info(
            "priority weight seed loaded rows=%d modes=%s",
            result.loaded,
            ",".join(item.value for item in result.modes),
        )
        return

    from app.priority.models import priority_weight_versions
    from app.priority.seed import load_records, priority_weight_seed_id

    loaded = 0
    for record in load_records(priority_dir):
        if record.mode is not mode:
            continue
        statement = pg_insert(priority_weight_versions).values(
            id=priority_weight_seed_id(record.mode, record.version),
            mode=record.mode,
            version=record.version,
            severity_weight=record.severity,
            urgency_weight=record.urgency,
            stock_gap_weight=record.stock_gap,
            freshness_weight=record.freshness,
            effective_from=record.effective_from,
            created_by=None,
            note=record.note,
        )
        statement = statement.on_conflict_do_update(
            constraint="uq_priority_weight_versions_mode_version",
            set_={
                "severity_weight": statement.excluded.severity_weight,
                "urgency_weight": statement.excluded.urgency_weight,
                "stock_gap_weight": statement.excluded.stock_gap_weight,
                "freshness_weight": statement.excluded.freshness_weight,
                "effective_from": statement.excluded.effective_from,
                "note": statement.excluded.note,
            },
        )
        session.execute(statement)
        loaded += 1
    logger.info("priority weight seed loaded rows=%d modes=%s", loaded, mode.value)


def _reset_priority_weights(session: Session, seed_dir: Path, *, mode: Mode = SEED_MODE) -> None:
    """Remove deterministic priority-weight seed rows before a seed reset.

    Not part of ``SeedResult.counts`` (the result keeps its documented dataset
    contract).  Admin-created versions are never touched: only the stable
    fixture ids are deleted. A REPLAY reset deletes only REPLAY ids, so a LIVE
    weight row (and its audit provenance) survives (BR-10).
    """

    priority_dir = _priority_fixtures_dir(seed_dir)
    if not (priority_dir / "weights.json").is_file():
        return
    if mode is SEED_MODE:
        from app.priority.seed import delete_seeded_priority_weights

        deleted = delete_seeded_priority_weights(session, fixtures_dir=priority_dir)
        if deleted:
            logger.info("priority weight seed reset rows=%d", deleted)
        return

    # REPLAY: ``app.replay.service.reset_replay`` is the sanctioned versioned
    # purge. It removes REPLAY weights with an explicit ``mode == REPLAY``
    # predicate before this function runs, so no versioned history is ever
    # deleted here (and LIVE history never is).
    logger.info("priority weight seed reset deferred to replay.reset")


def _reset_rule_thresholds(session: Session, seed_dir: Path, *, mode: Mode = SEED_MODE) -> None:
    """Remove deterministic threshold seed rows before their regions.

    Not part of ``SeedResult.counts`` (that result keeps its documented dataset
    contract); the deletion is nevertheless needed because ``rule_thresholds``
    references ``regions`` with ``RESTRICT``.  Rows cited by an alert are left
    in place and the region delete then fails loudly rather than erasing
    provenance. A REPLAY reset defers the versioned purge to
    ``app.replay.service.reset_replay`` (the sanctioned versioned exception,
    scoped to ``mode == REPLAY``).
    """

    rules_dir = _rules_fixtures_dir(seed_dir)
    if not (rules_dir / "thresholds.json").is_file():
        return
    if mode is SEED_MODE:
        from app.rules.seed import delete_seeded_rule_thresholds

        deleted = delete_seeded_rule_thresholds(session, fixtures_dir=rules_dir)
        if deleted:
            logger.info("rule threshold seed reset rows=%d", deleted)
        return

    logger.info("rule threshold seed reset deferred to replay.reset")


def load_seed(
    session: Session,
    *,
    fixtures_dir: str | Path | None = None,
    mode: Mode | str = SEED_MODE,
) -> SeedResult:
    """Upsert the seed dataset into ``session`` without committing.

    ``mode`` defaults to LIVE, so the existing seed contract is unchanged.
    REPLAY seeds the same checked-in dataset under the REPLAY namespace.
    """

    resolved_mode = mode if isinstance(mode, Mode) else Mode(mode)
    resolved_dir = _resolve_fixtures_dir(fixtures_dir)
    dataset = load_dataset(resolved_dir)
    _upsert_dataset(session, dataset, mode=resolved_mode)
    _load_rule_thresholds(session, resolved_dir, mode=resolved_mode)
    _load_priority_weights(session, resolved_dir, mode=resolved_mode)
    session.flush()
    result = SeedResult(action="load", mode=resolved_mode, counts=dataset.counts)
    logger.info(
        "seed load complete mode=%s rows=%d %s",
        result.mode.value,
        result.total,
        _format_counts(result.counts),
    )
    return result


def reset_seed(
    session: Session,
    *,
    fixtures_dir: str | Path | None = None,
    mode: Mode | str = SEED_MODE,
) -> SeedResult:
    """Delete only deterministically seeded rows of ``mode``, without committing.

    ``mode`` defaults to LIVE, preserving the original behaviour. REPLAY deletes
    only REPLAY-namespaced rows; LIVE rows are never touched (BR-10).

    A REPLAY reset is driven by :func:`app.replay.service.reset_replay`, which
    first purges REPLAY versioned history (one of the two REPLAY-only
    exceptions; the pre-existing LIVE seed-reset exemption for these tables is
    unchanged - ADR-0010 §3, ADR-0014 §7) before this function removes the
    dataset rows those thresholds reference.
    """

    resolved_mode = mode if isinstance(mode, Mode) else Mode(mode)
    resolved_dir = _resolve_fixtures_dir(fixtures_dir)
    dataset = load_dataset(resolved_dir)
    seeded = _seeded_ids(dataset, mode=resolved_mode)
    counts: dict[str, int] = {}

    # Synthetic REPLAY demo cases are seeded by ``app.seed load`` but are not
    # part of ``SeedResult.counts``; remove their deterministic ids first so a
    # direct REPLAY reset cannot hit the region/case RESTRICT edges.
    if (
        resolved_mode is Mode.REPLAY
        and (replay_cases_fixtures_dir(resolved_dir) / REPLAY_CASES_FILE).is_file()
    ):
        delete_seeded_replay_cases(session, fixtures_dir=resolved_dir)

    # Rule thresholds reference regions with RESTRICT and are not part of the
    # dataset counts above; remove the deterministic seed rows first.
    _reset_rule_thresholds(session, resolved_dir, mode=resolved_mode)
    _reset_priority_weights(session, resolved_dir, mode=resolved_mode)

    for key, model in RESET_ORDER:
        ids = seeded[key]
        statement = delete(model).where(model.id.in_(ids))
        if hasattr(model, "mode"):
            statement = statement.where(model.mode == resolved_mode)
        rowcount = session.execute(statement).rowcount
        counts[key] = max(rowcount, 0)

    result = SeedResult(action="reset", mode=resolved_mode, counts=counts)
    logger.info(
        "seed reset complete mode=%s rows=%d %s",
        result.mode.value,
        result.total,
        _format_counts(result.counts),
    )
    return result


__all__ = [
    "RESET_ORDER",
    "SEED_FIXTURE_DIR_ENV",
    "SeedDataError",
    "SeedResult",
    "default_seed_fixtures_dir",
    "load_seed",
    "reset_seed",
]
