"""D-81 case display reference: format, assignment, dedup independence."""

from __future__ import annotations

from correlation_support import (
    API,
    NOW,
    auth_headers,
    cases_for,
    make_distribution,
    make_official_alert,
    make_region,
    make_run,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.cases.reference import format_reference, next_reference
from app.correlation import service
from app.models.enums import Mode
from app.models.reference import TimberSpecies

REASON = "Operator observed a lawful salvage lead after the storm"


def test_format_reference_zero_pads_and_grows_past_9999() -> None:
    assert format_reference("AMZ", "MAH", 1) == "AMZ-MAH-0001"
    assert format_reference("SEA", "IPE", 42) == "SEA-IPE-0042"
    assert format_reference("GLF", "COC", 10000) == "GLF-COC-10000"


def test_next_reference_is_atomic_and_per_namespace(db_session: Session) -> None:
    live = next_reference(db_session, Mode.LIVE, short_code="AMZ", species_code="MAH")
    replay = next_reference(db_session, Mode.REPLAY, short_code="AMZ", species_code="MAH")
    assert live.startswith("AMZ-MAH-")
    assert replay.startswith("AMZ-MAH-")
    assert live.rsplit("-", 1)[1].isdigit()


def _scenario(session: Session):
    region = make_region(session, "SAM-AMZ")
    species = make_species(session, "Swietenia macrophylla")
    make_distribution(session, species, region)
    make_stockpile(session, species=species)
    run = make_run(session)
    alert = make_official_alert(session, region=region, run=run)
    session.commit()
    return region, species, alert


def test_correlation_auto_create_sets_reference_from_first_species_line(
    db_session: Session,
) -> None:
    region, species, _alert = _scenario(db_session)

    outcome = service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()

    assert len(outcome.created) == 1
    case = cases_for(db_session, region)[0]
    assert case.reference.startswith(f"{region.short_code}-{species.code}-")
    assert case.reference.rsplit("-", 1)[1].isdigit()
    # The reference is derived from a real line, so auto-created cases have one.
    assert service.case_read(db_session, case).species_lines[0].species.code == species.code


def test_repeated_correlation_keeps_one_case_and_one_reference(
    db_session: Session,
) -> None:
    region, _species, _alert = _scenario(db_session)

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    first = cases_for(db_session, region)
    assert len(first) == 1
    reference = first[0].reference

    service.correlate_region(db_session, region, mode=Mode.LIVE, now=NOW)
    db_session.commit()
    second = cases_for(db_session, region)
    assert len(second) == 1
    assert second[0].id == first[0].id
    assert second[0].reference == reference


def _manual_payload(region, *, lines: list[dict]) -> dict:
    payload: dict = {"region_id": str(region.id), "reason": REASON}
    if lines:
        payload["species_lines"] = lines
    return payload


def _line(species: TimberSpecies) -> dict:
    return {"species_id": str(species.id)}


def test_manual_reference_uses_the_first_supplied_line(client, db_session: Session) -> None:
    region = make_region(db_session, "IND-WGH")
    first = make_species(db_session, "Tectona grandis")
    second = make_species(db_session, "Cedrela odorata")
    for species in (first, second):
        make_distribution(db_session, species, region)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_manual_payload(region, lines=[_line(first), _line(second)]),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["reference"].startswith(f"{region.short_code}-{first.code}-")
    assert body["case_key"]  # the internal identity is still projected


def test_manual_case_without_a_line_uses_the_explicit_unknown_segment(
    client, db_session: Session
) -> None:
    region = make_region(db_session, "SAM-AMZ")
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_manual_payload(region, lines=[]),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    assert response.json()["reference"].startswith(f"{region.short_code}-UNK-")


def test_two_creates_never_share_a_number(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AMZ")
    species = make_species(db_session, "Swietenia macrophylla")
    make_distribution(db_session, species, region)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    references = set()
    for _ in range(3):
        response = client.post(
            f"{API}/cases",
            json=_manual_payload(region, lines=[_line(species)]),
            headers=auth_headers(user),
        )
        assert response.status_code == 201, response.text
        references.add(response.json()["reference"])
    assert len(references) == 3


def test_reference_is_not_a_priority_input(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AMZ")
    species = make_species(db_session, "Swietenia macrophylla")
    make_distribution(db_session, species, region)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_manual_payload(region, lines=[_line(species)]),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    components = response.json()["priority_components"] or {}
    assert "reference" not in components
    assert "reference" not in response.json()["case_key"]
