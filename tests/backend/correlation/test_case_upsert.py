"""Deterministic case upsert: stock-gap relevance, dedup, mode isolation (T1-13)."""

from __future__ import annotations

from datetime import timedelta

from correlation_support import (
    NOW,
    alert_links,
    audit_rows,
    cases_for,
    make_distribution,
    make_internal_alert,
    make_internal_context,
    make_official_alert,
    make_region,
    make_run,
    make_species,
    make_stockpile,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation import service
from app.correlation.rules import SUPPLY_UNKNOWN
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.enums import Mode, OpportunityStatus, PresenceStatus
from app.models.stockpile import SpeciesStockpile


def _live_scenario(session: Session):
    region = make_region(session, "SAM-AMZ")
    species = make_species(session, "Swietenia macrophylla")
    distribution = make_distribution(session, species, region)
    stockpile = make_stockpile(session, species=species)
    run = make_run(session)
    alert = make_official_alert(session, region=region, run=run)
    session.commit()
    return region, species, distribution, stockpile, run, alert


def test_creates_exactly_one_case_when_all_three_conditions_hold(db_session: Session) -> None:
    region, _species, _distribution, _stockpile, _run, alert = _live_scenario(db_session)

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(outcome.created) == 1
    cases = cases_for(db_session, region)
    assert len(cases) == 1
    case = cases[0]
    assert case.status is OpportunityStatus.OPEN
    assert case.owner_id is None
    assert case.version == 1
    # T1-14: creation now stores the deterministic explanation, not ``{}``.
    assert case.priority_components["formula_version"] == "priority-v2"
    assert case.priority_components["weights_version"] == 0
    assert case.priority_components["weights_source"] == "DEFAULT_CONSTANT"
    assert case.priority_components["score_state"] == "COMPUTED"
    assert float(case.priority_score) > 0
    assert case.dedup_key is not None and len(case.dedup_key) == 64
    assert case.case_key.startswith("SAM-AMZ-OFFICIAL-WIND-")
    assert alert_links(db_session, case.id) == {alert.id: "TRIGGER"}

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.created"]
    assert audits[0].actor_type.value == "SYSTEM"
    assert audits[0].after["alert_ids"] == [str(alert.id)]
    assert "demand_ids" not in audits[0].after


def test_repeating_the_same_evaluation_is_idempotent(db_session: Session) -> None:
    region, _species, _distribution, _stockpile, _run, _alert = _live_scenario(db_session)

    first = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    second = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(first.created) == 1
    assert second.created == ()
    assert second.updated == ()
    assert second.unchanged == first.created
    cases = cases_for(db_session, region)
    assert len(cases) == 1
    assert cases[0].case_key == cases_for(db_session, region)[0].case_key


def test_later_alert_in_the_group_is_added_as_context_not_a_duplicate(
    db_session: Session,
) -> None:
    region, _species, _distribution, _stockpile, run, first_alert = _live_scenario(db_session)
    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = cases_for(db_session, region)[0]

    second_alert = make_official_alert(
        db_session,
        region=region,
        run=run,
        alert_type="WIND",
        headline="Updated wind warning",
        fetched_at=NOW + timedelta(hours=1),
    )
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert outcome.updated == (case.id,)
    cases = cases_for(db_session, region)
    assert len(cases) == 1
    links = alert_links(db_session, case.id)
    assert links == {first_alert.id: "TRIGGER", second_alert.id: "OFFICIAL_CONTEXT"}
    assert [row.action for row in audit_rows(db_session, case.id)] == [
        "case.created",
        "case.updated",
    ]


def test_later_internal_alert_is_related(db_session: Session) -> None:
    region = make_region(db_session, "SEA-ISL")
    species = make_species(db_session, "Shorea leprosula")
    make_distribution(db_session, species, region)
    make_stockpile(db_session, species=species)
    run = make_run(db_session)
    point, threshold = make_internal_context(db_session, region)
    first_alert = make_internal_alert(
        db_session, region=region, run=run, point=point, threshold=threshold
    )
    db_session.commit()

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = cases_for(db_session, region)[0]

    second_alert = make_internal_alert(
        db_session,
        region=region,
        run=run,
        point=point,
        threshold=threshold,
        fetched_at=NOW + timedelta(hours=1),
    )
    db_session.commit()

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert alert_links(db_session, case.id) == {
        first_alert.id: "TRIGGER",
        second_alert.id: "RELATED",
    }


def test_no_stockpile_row_means_no_case(db_session: Session) -> None:
    region = make_region(db_session, "LAT-GULF")
    species = make_species(db_session, "Cedrela odorata")
    make_distribution(db_session, species, region)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run)
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []


def test_no_warning_means_no_case(db_session: Session) -> None:
    region = make_region(db_session, "IND-DEO")
    species = make_species(db_session, "Pterocarpus santalinus")
    make_distribution(db_session, species, region)
    make_stockpile(db_session, species=species)
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []


def test_unknown_supply_context_creates_no_case(db_session: Session) -> None:
    region = make_region(db_session, "CHN-YUN")
    species = make_species(db_session, "Dalbergia odorifera")
    make_distribution(db_session, species, region, PresenceStatus.UNKNOWN)
    make_stockpile(db_session, species=species)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run)
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []
    assert [item.reason for item in outcome.skipped] == [SUPPLY_UNKNOWN]


def test_missing_supply_row_creates_no_case(db_session: Session) -> None:
    region = make_region(db_session, "SEA-BOR")
    species = make_species(db_session, "Intsia bijuga")
    make_stockpile(db_session, species=species)
    run = make_run(db_session)
    make_official_alert(db_session, region=region, run=run)
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []


def test_live_and_replay_never_share_cases(db_session: Session) -> None:
    live_region, _live_species, _d, _live_stock, _live_run, live_alert = _live_scenario(db_session)

    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    replay_species = make_species(db_session, "Swietenia humilis")
    make_distribution(db_session, replay_species, replay_region)
    make_stockpile(db_session, species=replay_species, mode=Mode.REPLAY)
    replay_run = make_run(db_session, mode=Mode.REPLAY)
    replay_alert = make_official_alert(db_session, region=replay_region, run=replay_run)
    db_session.commit()

    live_outcome = service.correlate_region(db_session, live_region, mode=Mode.LIVE, now=NOW)
    replay_outcome = service.correlate_region(db_session, replay_region, mode=Mode.REPLAY, now=NOW)
    db_session.commit()

    assert len(live_outcome.created) == 1
    assert len(replay_outcome.created) == 1
    live_cases = cases_for(db_session, live_region, mode=Mode.LIVE)
    replay_cases = cases_for(db_session, replay_region, mode=Mode.REPLAY)
    assert len(live_cases) == 1
    assert len(replay_cases) == 1
    assert live_cases[0].mode is Mode.LIVE
    assert replay_cases[0].mode is Mode.REPLAY
    assert alert_links(db_session, live_cases[0].id) == {live_alert.id: "TRIGGER"}
    assert alert_links(db_session, replay_cases[0].id) == {replay_alert.id: "TRIGGER"}

    # Evaluating a REPLAY region with LIVE-mode data cannot create a case.
    empty = service.correlate_region(db_session, replay_region, mode=Mode.LIVE, now=NOW)
    assert empty.created == ()


def test_terminal_case_is_not_resurrected(db_session: Session) -> None:
    region, _species, _distribution, _stockpile, run, _alert = _live_scenario(db_session)
    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    case = cases_for(db_session, region)[0]
    case.status = OpportunityStatus.CLOSED
    db_session.commit()

    make_official_alert(
        db_session,
        region=region,
        run=run,
        alert_type="WIND",
        fetched_at=NOW + timedelta(hours=2),
    )
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert outcome.terminal == (case.id,)
    refreshed = db_session.get(AcquisitionOpportunity, case.id)
    assert refreshed is not None
    assert refreshed.status is OpportunityStatus.CLOSED
    assert len(alert_links(db_session, case.id)) == 1


def test_zero_stockpile_gap_means_no_automatic_case(db_session: Session) -> None:
    """BR-04: once stock and confirmed transport cover the target, no case."""

    region = make_region(db_session, "SAM-AMZ")
    species = make_species(db_session, "Swietenia macrophylla")
    make_distribution(db_session, species, region)
    make_official_alert(db_session, region=region, run=make_run(db_session))
    stockpile = make_stockpile(db_session, species=species, mode=Mode.LIVE, desired_m3=0)
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []
    assert stockpile.desired_m3 == 0


def test_missing_stockpile_row_means_no_automatic_case(db_session: Session) -> None:
    """A missing stockpile row is a data gap, not an implicit positive gap."""

    region = make_region(db_session, "IND-DEO")
    species = make_species(db_session, "Pterocarpus santalinus")
    make_distribution(db_session, species, region)
    make_stockpile(db_session, species=species)
    make_official_alert(db_session, region=region, run=make_run(db_session))
    db_session.execute(
        SpeciesStockpile.__table__.delete().where(SpeciesStockpile.species_id == species.id)
    )
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert outcome.created == ()
    assert cases_for(db_session, region) == []


def test_one_hazard_is_one_case_with_one_line_per_species(db_session: Session) -> None:
    """ADR-0020 §3.6: the dedup key has no species segment."""

    region = make_region(db_session, "SEA-ISL")
    first = make_species(db_session, "Shorea leprosula")
    second = make_species(db_session, "Intsia bijuga")
    make_distribution(db_session, first, region)
    make_distribution(db_session, second, region)
    make_stockpile(db_session, species=first)
    make_stockpile(db_session, species=second)
    make_official_alert(db_session, region=region, run=make_run(db_session))
    db_session.commit()

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(outcome.created) == 1
    cases = cases_for(db_session, region)
    assert len(cases) == 1
    case = cases[0]
    assert len({case.dedup_key}) == 1
    lines = list(
        db_session.scalars(select(CaseSpeciesLine).where(CaseSpeciesLine.opportunity_id == case.id))
    )
    assert {line.species_id for line in lines} == {first.id, second.id}
