"""Region-scoped directory listing and filters (P1-08, BR-03)."""

from __future__ import annotations

from contractors_support import (
    API,
    auth_headers,
    make_contractor,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, CoverageLevel, Mode


def _setup(session: Session):
    region_a = make_region(session, "SAM-AMZ")
    region_b = make_region(session, "LAT-GULF")
    specialist = make_user(session, roles=["specialist"], region_ids=[region_a.id])
    unrestricted = make_user(session, roles=["manager"], region_ids=["*"])

    approved = make_contractor(
        session,
        name="VerdeOrigen Ltda",
        status=ApprovalStatus.APPROVED,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
        capabilities=["SALVAGE", "TRANSPORT"],
        languages=["pt-BR"],
        country="Brazil",
    )
    pending = make_contractor(
        session,
        name="Selva Legal S.A.S.",
        status=ApprovalStatus.PENDING,
        coverage=[(region_a, CoverageLevel.SECONDARY)],
        capabilities=["EXPORT_DOCS"],
        languages=["es-CO"],
        country="Colombia",
    )
    other_region = make_contractor(
        session,
        name="Maderas del Golfo",
        status=ApprovalStatus.APPROVED,
        coverage=[(region_b, CoverageLevel.PRIMARY)],
        capabilities=["SALVAGE"],
        languages=["es-MX"],
        country="Mexico",
    )
    session.commit()
    return region_a, region_b, specialist, unrestricted, approved, pending, other_region


def test_specialist_sees_only_their_region(client, db_session: Session) -> None:
    region_a, region_b, specialist, *_rest = _setup(db_session)
    headers = auth_headers(specialist)

    response = client.get(f"{API}/regions/{region_a.id}/contractors", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["region"]["code"] == "SAM-AMZ"
    assert {item["name"] for item in body["items"]} == {
        "VerdeOrigen Ltda",
        "Selva Legal S.A.S.",
    }
    assert body["count"] == 2

    # Out-of-scope region never leaks the other region's contractors.
    forbidden = client.get(f"{API}/regions/{region_b.id}/contractors", headers=headers)
    assert forbidden.status_code == 403
    assert "Maderas del Golfo" not in forbidden.text


def test_unrestricted_role_sees_every_region(client, db_session: Session) -> None:
    _region_a, region_b, _specialist, unrestricted, *_rest = _setup(db_session)
    headers = auth_headers(unrestricted)

    response = client.get(f"{API}/regions/{region_b.id}/contractors", headers=headers)
    assert response.status_code == 200, response.text
    assert [item["name"] for item in response.json()["items"]] == ["Maderas del Golfo"]


def test_status_filter(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _unrestricted, *_rest = _setup(db_session)
    headers = auth_headers(specialist)

    approved = client.get(
        f"{API}/regions/{region_a.id}/contractors",
        params={"status": "APPROVED"},
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert [item["name"] for item in approved.json()["items"]] == ["VerdeOrigen Ltda"]

    pending = client.get(
        f"{API}/regions/{region_a.id}/contractors",
        params={"status": "PENDING"},
        headers=headers,
    )
    assert [item["name"] for item in pending.json()["items"]] == ["Selva Legal S.A.S."]

    rejected = client.get(
        f"{API}/regions/{region_a.id}/contractors",
        params={"status": "REJECTED"},
        headers=headers,
    )
    assert rejected.status_code == 200
    assert rejected.json()["items"] == []
    assert rejected.json()["count"] == 0


def test_capability_and_language_filters(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _unrestricted, *_rest = _setup(db_session)
    headers = auth_headers(specialist)
    url = f"{API}/regions/{region_a.id}/contractors"

    by_capability = client.get(url, params={"capability": "salvage"}, headers=headers)
    assert by_capability.status_code == 200, by_capability.text
    assert [item["name"] for item in by_capability.json()["items"]] == ["VerdeOrigen Ltda"]

    by_language = client.get(url, params={"language": "es-CO"}, headers=headers)
    assert [item["name"] for item in by_language.json()["items"]] == ["Selva Legal S.A.S."]

    combined = client.get(
        url,
        params={"capability": "EXPORT_DOCS", "language": "es-CO"},
        headers=headers,
    )
    assert [item["name"] for item in combined.json()["items"]] == ["Selva Legal S.A.S."]

    no_match = client.get(url, params={"language": "en-US"}, headers=headers)
    assert no_match.status_code == 200
    assert no_match.json()["items"] == []


def test_free_text_search_does_not_treat_wildcards_as_syntax(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _unrestricted, *_rest = _setup(db_session)
    headers = auth_headers(specialist)
    url = f"{API}/regions/{region_a.id}/contractors"

    match = client.get(url, params={"q": "verde"}, headers=headers)
    assert [item["name"] for item in match.json()["items"]] == ["VerdeOrigen Ltda"]

    literal_percent = client.get(url, params={"q": "%"}, headers=headers)
    assert literal_percent.status_code == 200
    assert literal_percent.json()["items"] == []


def test_region_scoping_requires_authentication(client, db_session: Session) -> None:
    region_a, *_rest = _setup(db_session)
    response = client.get(f"{API}/regions/{region_a.id}/contractors")
    assert response.status_code == 401
    assert "VerdeOrigen" not in response.text


def test_replay_contractor_never_appears_in_live_queries(client, db_session: Session) -> None:
    region_a, _region_b, specialist, _unrestricted, *_rest = _setup(db_session)
    replay_contractor = make_contractor(
        db_session,
        name="Replay Only Contractors",
        status=ApprovalStatus.APPROVED,
        coverage=[(region_a, CoverageLevel.PRIMARY)],
        capabilities=["SALVAGE"],
        mode=Mode.REPLAY,
    )
    db_session.commit()
    headers = auth_headers(specialist)

    listed = client.get(f"{API}/regions/{region_a.id}/contractors", headers=headers)
    assert listed.status_code == 200
    assert "Replay Only Contractors" not in {item["name"] for item in listed.json()["items"]}

    detail = client.get(f"{API}/contractors/{replay_contractor.id}", headers=headers)
    assert detail.status_code == 404
