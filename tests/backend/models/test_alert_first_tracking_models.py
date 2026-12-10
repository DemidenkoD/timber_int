"""Species lines, award, permissions and profile models (v0.3).

Database-backed constraint and default tests for migration ``0007`` (T1-30,
ADR-0019). They use the dedicated test database and roll back after each test.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from t102a_support import make_region, make_user

from app.models import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    Contractor,
    RuleThreshold,
    SpeciesDistribution,
    TimberSpecies,
    User,
)
from app.models.enums import (
    SPECIES_LINE_UNIT,
    ApprovalStatus,
    HazardClass,
    ImpactTier,
    Mode,
    OpportunityStatus,
    PresenceStatus,
)
from app.models.rules import RuleMetric

pytestmark = pytest.mark.db

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

_REF_COUNTER = itertools.count(1)


def _species() -> TimberSpecies:
    return TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=f"Swietenia testii {uuid.uuid4().hex[:8]}",
        common_names=["Test mahogany"],
        uses=["furniture"],
        cites_appendix="II",
        source_refs=[],
    )


def _contractor(mode: Mode = Mode.LIVE) -> Contractor:
    return Contractor(
        id=uuid.uuid4(),
        name=f"Fictional Timber Co {uuid.uuid4().hex[:6]}",
        country="Brazil",
        languages=["pt"],
        approval_status=ApprovalStatus.APPROVED,
        qualifications=[],
        cooperation_history={},
        fictional=True,
        mode=mode,
    )


def _opportunity(region, mode: Mode = Mode.LIVE) -> AcquisitionOpportunity:
    return AcquisitionOpportunity(
        id=uuid.uuid4(),
        case_key=f"case-{uuid.uuid4().hex}",
        title="Test opportunity",
        region_id=region.id,
        reference=f"TST-MAH-{next(_REF_COUNTER):04d}",
        status=OpportunityStatus.OPEN,
        mode=mode,
    )


# --- awarded contractor -----------------------------------------------------


def test_award_fk_rejects_unknown_contractor(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    opportunity = _opportunity(region)
    opportunity.awarded_contractor_id = uuid.uuid4()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(opportunity)
        db.flush()


def test_award_contractor_delete_is_restricted(db) -> None:
    region = make_region()
    contractor = _contractor()
    db.add_all([region, contractor])
    db.flush()

    opportunity = _opportunity(region)
    opportunity.awarded_contractor_id = contractor.id
    db.add(opportunity)
    db.flush()

    # Migration 0007 backfills awards from communications, so a historical
    # award must not be lost by deleting the contractor.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(contractor)
        db.flush()


def test_case_without_award_is_null(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    assert opportunity.awarded_contractor_id is None


# --- CaseSpeciesLine --------------------------------------------------------


def test_case_species_line_defaults_and_round_trip(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()
    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    line = CaseSpeciesLine(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        species_id=species.id,
        expected_volume_m3=12.5,
        acquired_volume_m3=None,
        mode=Mode.LIVE,
    )
    db.add(line)
    db.flush()
    db.refresh(line)

    assert line.unit == SPECIES_LINE_UNIT == "m³"
    assert line.acquired_volume_m3 is None


def test_case_species_line_unique_key_is_case_and_species(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()
    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    db.add(
        CaseSpeciesLine(
            id=uuid.uuid4(),
            opportunity_id=opportunity.id,
            species_id=species.id,
            mode=Mode.LIVE,
        )
    )
    db.flush()

    # A second line for the same species on the same case must collide.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=opportunity.id,
                species_id=species.id,
                mode=Mode.LIVE,
            )
        )
        db.flush()

    # A different species is a different line.
    other = _species()
    db.add(other)
    db.flush()
    db.add(
        CaseSpeciesLine(
            id=uuid.uuid4(),
            opportunity_id=opportunity.id,
            species_id=other.id,
            mode=Mode.LIVE,
        )
    )
    db.flush()


@pytest.mark.parametrize(
    "expected,acquired",
    [
        (-1, None),
        (None, -0.001),
    ],
)
def test_case_species_line_negative_volumes_rejected(db, expected, acquired) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()
    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=opportunity.id,
                species_id=species.id,
                expected_volume_m3=expected,
                acquired_volume_m3=acquired,
                mode=Mode.LIVE,
            )
        )
        db.flush()


def test_case_species_line_unit_is_m3_only(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()
    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                opportunity_id=opportunity.id,
                species_id=species.id,
                unit="t",
                mode=Mode.LIVE,
            )
        )
        db.flush()


def test_case_species_line_delete_behaviour_is_restrict(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()
    opportunity = _opportunity(region)
    db.add(opportunity)
    db.flush()

    line = CaseSpeciesLine(
        id=uuid.uuid4(),
        opportunity_id=opportunity.id,
        species_id=species.id,
        mode=Mode.LIVE,
    )
    db.add(line)
    db.flush()

    # The line is durable: neither the owning case nor the species can vanish
    # underneath it (D-63; rows are replaced through the case version, not
    # cascade-deleted).
    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(opportunity)
        db.flush()


# --- RuleThreshold hazard/impact -------------------------------------------


def test_rule_threshold_classification_defaults_and_round_trip(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    defaulted = RuleThreshold(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        region_id=region.id,
        rule_id="T130-DEFAULT-01",
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=None,
        threshold_value=None,
        severity="HIGH",
        enabled=True,
        effective_from=NOW,
    )
    # A WIND_GUST rule needs its payload; use the weather-code shape instead.
    defaulted.metric = RuleMetric.COMPOUND
    defaulted.all_of_rule_ids = ["A", "B"]
    db.add(defaulted)
    db.flush()
    db.refresh(defaulted)

    assert defaulted.hazard_class is HazardClass.OTHER
    assert defaulted.impact_tier is ImpactTier.ADVISORY

    explicit = RuleThreshold(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        region_id=region.id,
        rule_id="T130-WIND-01",
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=None,
        threshold_value=90,
        severity="HIGH",
        hazard_class=HazardClass.WIND,
        impact_tier=ImpactTier.IMPACTFUL,
        enabled=True,
        effective_from=NOW,
    )
    # The payload CHECK requires the comparator for a measured metric.
    from app.models.rules import RuleComparator

    explicit.comparator = RuleComparator.GTE
    db.add(explicit)
    db.flush()
    db.refresh(explicit)

    assert explicit.hazard_class is HazardClass.WIND
    assert explicit.impact_tier is ImpactTier.IMPACTFUL


def test_rule_threshold_invalid_hazard_class_rejected(db) -> None:
    region = make_region()
    db.add(region)
    db.flush()

    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=Mode.LIVE,
        region_id=region.id,
        rule_id="T130-INVALID-01",
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=None,
        threshold_value=90,
        severity="HIGH",
        enabled=True,
        effective_from=NOW,
    )
    from app.models.rules import RuleComparator

    threshold.comparator = RuleComparator.GTE
    db.add(threshold)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text("UPDATE rule_thresholds SET hazard_class = 'TSUNAMI' WHERE id = :id"),
            {"id": threshold.id},
        )
        db.flush()


# --- SpeciesDistribution profile -------------------------------------------


def test_distribution_profile_defaults_to_empty_object(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()

    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=PresenceStatus.NATIVE,
        provenance={"source": "fixture"},
    )
    db.add(distribution)
    db.flush()
    db.refresh(distribution)

    assert distribution.habitat is None
    assert distribution.salvage_suitability is None
    assert distribution.hazard_susceptibility == {}


def test_distribution_susceptibility_must_be_an_object(db) -> None:
    region = make_region()
    species = _species()
    db.add_all([region, species])
    db.flush()

    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=PresenceStatus.NATIVE,
    )
    db.add(distribution)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text(
                "UPDATE species_distributions SET hazard_susceptibility = '[]'::jsonb"
                " WHERE id = :id"
            ),
            {"id": distribution.id},
        )
        db.flush()


# --- User permissions -------------------------------------------------------


def test_user_permissions_default_to_empty_list(db) -> None:
    user = make_user()
    db.add(user)
    db.flush()
    db.refresh(user)

    assert user.permissions == []


def test_user_permissions_must_be_an_array(db) -> None:
    user = make_user()
    db.add(user)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            sa.text("UPDATE users SET permissions = '{\"CASE_OPEN\": true}'::jsonb WHERE id = :id"),
            {"id": user.id},
        )
        db.flush()


def test_user_can_store_case_open_permission(db) -> None:
    user = make_user()
    user.permissions = ["CASE_OPEN"]
    db.add(user)
    db.flush()

    stored = db.scalar(select(User).where(User.id == user.id))
    assert stored is not None
    assert stored.permissions == ["CASE_OPEN"]
