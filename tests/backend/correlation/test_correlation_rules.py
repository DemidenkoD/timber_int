"""Pure correlation rules: no database, no clock (P1-10, BR-04, BR-07)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from app.correlation.rules import (
    NO_SUPPLY_CONTEXT,
    SUPPLY_UNKNOWN,
    AlertSignal,
    CorrelationSnapshot,
    RegionSignal,
    SpeciesSignal,
    SupplyContext,
    case_key_for,
    dedup_key_for,
    evaluate,
    relationship_for,
)
from app.models.enums import AlertRelationship, Mode, PresenceStatus
from app.models.weather import AlertKind

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

REGION_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SPECIES_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER_SPECIES_ID = uuid.UUID("44444444-4444-4444-4444-444444444444")


def _region() -> RegionSignal:
    return RegionSignal(region_id=REGION_ID, code="SAM-AMZ", name="Amazon", mode=Mode.LIVE)


def _alert(
    *,
    alert_id: uuid.UUID | None = None,
    kind: AlertKind = AlertKind.INTERNAL,
    rule_id: str | None = "SEA-GUST-01",
    alert_type: str = "WIND_GUST",
    fetched_at: datetime = NOW,
) -> AlertSignal:
    return AlertSignal(
        alert_id=alert_id or uuid.uuid4(),
        alert_kind=kind,
        alert_type=alert_type,
        rule_id=rule_id,
        severity="HIGH",
        urgency="IMMEDIATE",
        headline="Gust threshold exceeded",
        fetched_at=fetched_at,
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=6),
    )


def _species(
    species_id: uuid.UUID = SPECIES_ID, name: str = "Swietenia macrophylla"
) -> SpeciesSignal:
    return SpeciesSignal(species_id=species_id, species_name=name)


def _snapshot(
    *,
    alerts: tuple[AlertSignal, ...],
    species: tuple[SpeciesSignal, ...],
    presence: PresenceStatus | None = PresenceStatus.NATIVE,
    unknown_species: frozenset[uuid.UUID] = frozenset(),
) -> CorrelationSnapshot:
    supply = {}
    if presence is not None:
        for item in species:
            supply[item.species_id] = SupplyContext(
                species_id=item.species_id, presence_status=presence
            )
    for species_id in unknown_species:
        supply[species_id] = SupplyContext(
            species_id=species_id, presence_status=PresenceStatus.UNKNOWN
        )
    return CorrelationSnapshot(
        region=_region(),
        alerts=alerts,
        species=species,
        supply=supply,
    )


def test_keys_are_deterministic_and_mode_scoped() -> None:
    first = dedup_key_for(
        mode=Mode.LIVE,
        region_id=REGION_ID,
        trigger_key="internal:SEA-GUST-01",
    )
    second = dedup_key_for(
        mode=Mode.LIVE,
        region_id=REGION_ID,
        trigger_key="internal:SEA-GUST-01",
    )
    replay = dedup_key_for(
        mode=Mode.REPLAY,
        region_id=REGION_ID,
        trigger_key="internal:SEA-GUST-01",
    )
    assert first == second
    assert replay != first
    assert len(first) == 64
    # v0.3 formula: sha256(region_id | trigger_key | mode), no species segment.
    assert first == hashlib.sha256(f"{REGION_ID}|internal:SEA-GUST-01|LIVE".encode()).hexdigest()

    case_key = case_key_for(
        region_code="SAM-AMZ",
        trigger_key="internal:SEA-GUST-01",
        dedup_key=first,
    )
    assert case_key == case_key_for(
        region_code="SAM-AMZ",
        trigger_key="internal:SEA-GUST-01",
        dedup_key=first,
    )
    assert case_key.startswith("SAM-AMZ-INTERNAL-SEA-GUST-01-")
    assert len(case_key) <= 128


def test_all_three_conditions_produce_one_candidate() -> None:
    alert = _alert()
    plan = evaluate(_snapshot(alerts=(alert,), species=(_species(),)))

    assert len(plan.candidates) == 1
    candidate = plan.candidates[0]
    assert candidate.trigger.alert_id == alert.alert_id
    assert candidate.species.species_id == SPECIES_ID
    assert candidate.presence_status is PresenceStatus.NATIVE
    assert plan.skipped == ()


def test_no_stockpile_species_means_no_case_but_no_error() -> None:
    plan = evaluate(_snapshot(alerts=(_alert(),), species=()))
    assert plan.candidates == ()
    assert plan.skipped == ()


def test_no_alert_means_no_case() -> None:
    plan = evaluate(_snapshot(alerts=(), species=(_species(),)))
    assert plan.candidates == ()


def test_missing_supply_context_skips_with_an_explicit_reason() -> None:
    plan = evaluate(_snapshot(alerts=(_alert(),), species=(_species(),), presence=None))
    assert plan.candidates == ()
    assert [item.reason for item in plan.skipped] == [NO_SUPPLY_CONTEXT]


def test_unknown_supply_context_is_not_an_all_clear() -> None:
    plan = evaluate(
        _snapshot(alerts=(_alert(),), species=(_species(),), presence=PresenceStatus.UNKNOWN)
    )
    assert plan.candidates == ()
    assert [item.reason for item in plan.skipped] == [SUPPLY_UNKNOWN]


def test_alerts_group_into_one_multi_alert_case() -> None:
    first = _alert(fetched_at=NOW, alert_id=uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001"))
    later = _alert(fetched_at=NOW + timedelta(hours=1))
    plan = evaluate(_snapshot(alerts=(later, first), species=(_species(),)))

    assert len(plan.candidates) == 1
    candidate = plan.candidates[0]
    assert [alert.alert_id for alert in candidate.alerts] == [first.alert_id, later.alert_id]
    assert relationship_for(candidate.alerts[0], first=True) is AlertRelationship.TRIGGER
    assert relationship_for(candidate.alerts[1], first=False) is AlertRelationship.RELATED


def test_official_warning_later_in_group_is_official_context() -> None:
    first = _alert(kind=AlertKind.OFFICIAL, rule_id=None, alert_type="WIND")
    later = _alert(
        kind=AlertKind.OFFICIAL,
        rule_id=None,
        alert_type="wind",
        fetched_at=NOW + timedelta(hours=1),
    )
    plan = evaluate(_snapshot(alerts=(first, later), species=(_species(),)))
    assert len(plan.candidates) == 1
    candidate = plan.candidates[0]
    assert relationship_for(candidate.alerts[0], first=True) is AlertRelationship.TRIGGER
    assert relationship_for(candidate.alerts[1], first=False) is AlertRelationship.OFFICIAL_CONTEXT


def test_distinct_groups_stay_distinct_cases() -> None:
    internal = _alert(kind=AlertKind.INTERNAL, rule_id="SEA-GUST-01")
    official = _alert(kind=AlertKind.OFFICIAL, rule_id=None, alert_type="WIND")
    plan = evaluate(_snapshot(alerts=(internal, official), species=(_species(),)))
    assert len(plan.candidates) == 2
    assert {candidate.trigger_group for candidate in plan.candidates} == {
        "internal:SEA-GUST-01",
        "official:WIND",
    }


def test_species_order_is_deterministic_and_one_hazard_has_one_key() -> None:
    second = _species(OTHER_SPECIES_ID, "Hymenaea courbaril")
    plan = evaluate(_snapshot(alerts=(_alert(),), species=(second, _species())))
    assert [candidate.species.species_name for candidate in plan.candidates] == [
        "Hymenaea courbaril",
        "Swietenia macrophylla",
    ]
    # One hazard = one case: both candidates share the trigger-group business
    # key and are merged by the DB layer as two species lines.
    assert len({candidate.dedup_key for candidate in plan.candidates}) == 1
    assert len({candidate.case_key for candidate in plan.candidates}) == 1
