"""Region-scoped catalogue reads (P1-07, BR-02, D-17/D-34/D-37, AC-05)."""

from __future__ import annotations

import json
import uuid

from catalogue_support import (
    API,
    PROVENANCE_GULF,
    PROVENANCE_SAM,
    auth_headers,
    make_region,
    make_species,
    make_user,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.enums import PresenceStatus


def _seed(session: Session):
    sam = make_region(session, "SAM-AMZ")
    gulf = make_region(session, "LAT-GULF")
    user = make_user(session, roles=["specialist"], region_ids=[sam.id])
    species = make_species(
        session,
        scientific_name="Swietenia macrophylla",
        common_names=["Big-leaf mahogany"],
        distributions=[
            (sam, PresenceStatus.NATIVE, PROVENANCE_SAM),
            (gulf, PresenceStatus.NATIVE, PROVENANCE_GULF),
        ],
    )
    session.commit()
    return sam, gulf, user, species


def _list_url(region_id) -> str:
    return f"{API}/regions/{region_id}/species"


def _detail_url(region_id, species_id) -> str:
    return f"{API}/regions/{region_id}/species/{species_id}"


def test_nested_region_path_is_required(client: TestClient, db_session: Session) -> None:
    sam, _gulf, user, species = _seed(db_session)
    headers = auth_headers(user)

    # The old query-parameter shape is not part of the frozen contract.
    assert client.get(f"{API}/catalogue", headers=headers).status_code == 404
    assert client.get(f"{API}/catalogue?region_id={sam.id}", headers=headers).status_code == 404
    assert (
        client.get(f"{API}/catalogue/{species.id}?region_id={sam.id}", headers=headers).status_code
        == 404
    )

    malformed_region = client.get(f"{API}/regions/not-a-uuid/species", headers=headers)
    assert malformed_region.status_code == 422
    assert malformed_region.json()["code"] == "VALIDATION_ERROR"

    malformed_mode = client.get(f"{_list_url(sam.id)}?mode=SOMETIME", headers=headers)
    assert malformed_mode.status_code == 422


def test_region_outside_scope_is_forbidden(client: TestClient, db_session: Session) -> None:
    _sam, gulf, user, species = _seed(db_session)
    headers = auth_headers(user)

    response = client.get(_list_url(gulf.id), headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"

    detail = client.get(_detail_url(gulf.id, species.id), headers=headers)
    assert detail.status_code == 403

    # A random region id is also 403, not 404: a scoped caller cannot probe
    # the region table.
    probe = client.get(_list_url(uuid.uuid4()), headers=headers)
    assert probe.status_code == 403


def test_unknown_region_in_requested_mode_is_404(client: TestClient, db_session: Session) -> None:
    _sam, _gulf, _user, _species = _seed(db_session)
    wildcard = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    headers = auth_headers(wildcard)

    assert client.get(_list_url(uuid.uuid4()), headers=headers).status_code == 404


def test_wildcard_scope_still_needs_an_explicit_region_path(
    client: TestClient, db_session: Session
) -> None:
    sam, gulf, _user, _species = _seed(db_session)
    wildcard = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    headers = auth_headers(wildcard)
    # No region path segment means no operational read: the request is
    # rejected rather than falling back to an unscoped list.
    assert client.get(f"{API}/regions/species", headers=headers).status_code in {
        404,
        422,
    }

    for region in (sam, gulf):
        response = client.get(_list_url(region.id), headers=headers)
        assert response.status_code == 200
        assert response.json()["region"]["code"] == region.code


def test_mode_defaults_to_live(client: TestClient, db_session: Session) -> None:
    sam, _gulf, _user, _species = _seed(db_session)
    wildcard = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    headers = auth_headers(wildcard)

    default = client.get(_list_url(sam.id), headers=headers)
    assert default.status_code == 200
    assert default.json()["mode"] == "LIVE"

    explicit = client.get(f"{_list_url(sam.id)}?mode=LIVE", headers=headers)
    assert explicit.status_code == 200
    assert explicit.json()["mode"] == "LIVE"

    # The LIVE region id does not exist in the REPLAY namespace.
    replay = client.get(f"{_list_url(sam.id)}?mode=REPLAY", headers=headers)
    assert replay.status_code == 404


def test_unauthenticated_is_401(client: TestClient, db_session: Session) -> None:
    sam, _gulf, _user, species = _seed(db_session)
    assert client.get(_list_url(sam.id)).status_code == 401
    assert client.get(_detail_url(sam.id, species.id)).status_code == 401


def test_no_role_is_forbidden(client: TestClient, db_session: Session) -> None:
    sam, _gulf, _user, _species = _seed(db_session)
    norole = make_user(db_session, roles=[], region_ids=[sam.id])
    db_session.commit()

    response = client.get(_list_url(sam.id), headers=auth_headers(norole))
    assert response.status_code == 403


def test_list_reports_region_presence_with_provenance(
    client: TestClient, db_session: Session
) -> None:
    sam, _gulf, user, _species = _seed(db_session)
    response = client.get(_list_url(sam.id), headers=auth_headers(user))
    assert response.status_code == 200
    body = response.json()

    assert body["mode"] == "LIVE"
    assert body["region"]["id"] == str(sam.id)
    assert body["region"]["code"] == "SAM-AMZ"
    assert body["total"] == 1
    assert "not supply" in body["notice"].lower()

    item = body["items"][0]
    assert item["scientific_name"] == "Swietenia macrophylla"
    assert item["common_names"] == ["Big-leaf mahogany"]
    assert item["family"] == "Meliaceae"
    assert item["uses"] == ["furniture", "cabinetry"]
    assert item["cites_appendix"] == "II"
    assert item["conservation_status"].startswith("Vulnerable")
    assert item["last_reviewed_at"].startswith("2026-12-01")

    presence = item["presence"]
    assert presence["region_id"] == str(sam.id)
    assert presence["status"] == "NATIVE"
    assert presence["recorded"] is True
    assert presence["source"].startswith("Kew")
    assert presence["source_url"] == "https://powo.science.kew.org/"
    assert presence["accessed_at"] == "2026-12-06"

    assert item["conservation_sources"][0]["source"].startswith("CITES")
    assert item["conservation_sources"][0]["source_url"].startswith("https://")
    assert item["conservation_sources"][0]["accessed_at"] == "2026-12-06"

    assert item["regulatory_references"][0]["jurisdiction"] == "CITES"
    assert item["regulatory_references"][0]["source_date"] == "2026-12-06"


def test_catalogue_presence_supply_and_eligibility_stay_separate(
    client: TestClient, db_session: Session
) -> None:
    sam, _gulf, user, _species = _seed(db_session)
    item = client.get(_list_url(sam.id), headers=auth_headers(user)).json()["items"][0]

    assert item["presence"]["status"] == "NATIVE"
    assert item["supply"]["status"] == "NOT_ASSESSED"
    assert item["legal_eligibility"]["status"] == "NOT_ASSESSED"
    assert "commercial availability" in item["supply"]["note"].lower()
    assert "human compliance review" in item["legal_eligibility"]["note"].lower()


def test_other_region_distribution_rows_never_leak(client: TestClient, db_session: Session) -> None:
    sam, gulf, user, species = _seed(db_session)
    headers = auth_headers(user)

    body = client.get(_list_url(sam.id), headers=headers).text
    assert "LAT-GULF" not in body
    assert str(gulf.id) not in body
    assert "2026-12-05" not in body  # the GULF provenance access date

    detail = client.get(_detail_url(sam.id, species.id), headers=headers)
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["species"]["presence"]["region_code"] == "SAM-AMZ"
    assert payload["species"]["presence"]["accessed_at"] == "2026-12-06"
    dumped = json.dumps(payload)
    assert "LAT-GULF" not in dumped
    assert str(gulf.id) not in dumped


def test_operational_list_hides_species_without_a_region_row(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    gulf = make_region(db_session, "LAT-GULF")
    user = make_user(db_session, roles=["manager"], region_ids=[sam.id])
    species = make_species(
        db_session,
        scientific_name="Dalbergia nigra",
        conservation_status=None,
        last_reviewed_at=None,
        distributions=[(gulf, PresenceStatus.NATIVE, PROVENANCE_GULF)],
    )
    db_session.commit()
    headers = auth_headers(user)

    listing = client.get(_list_url(sam.id), headers=headers).json()
    assert listing["total"] == 0
    assert listing["items"] == []

    # A deep link is explicit, not faked: UNKNOWN is not evidence of absence.
    detail = client.get(_detail_url(sam.id, species.id), headers=headers)
    assert detail.status_code == 200
    item = detail.json()["species"]
    assert item["presence"]["status"] == "UNKNOWN"
    assert item["presence"]["recorded"] is False
    assert item["conservation_status"] is None
    assert item["last_reviewed_at"] is None
    assert "not evidence of absence" in item["presence"]["note"].lower()
    assert "LAT-GULF" not in json.dumps(item)


def test_unknown_species_is_404(client: TestClient, db_session: Session) -> None:
    sam, _gulf, user, _species = _seed(db_session)
    response = client.get(_detail_url(sam.id, uuid.uuid4()), headers=auth_headers(user))
    assert response.status_code == 404


def _seed_filter_set(session: Session):
    sam = make_region(session, "SAM-AMZ")
    user = make_user(session, roles=["specialist"], region_ids=[sam.id])
    make_species(
        session,
        scientific_name="Swietenia macrophylla",
        common_names=["Big-leaf mahogany"],
        family="Meliaceae",
        uses=["furniture", "veneer"],
        cites_appendix="II",
        conservation_status="Vulnerable (IUCN, verify)",
        distributions=[(sam, PresenceStatus.NATIVE, PROVENANCE_SAM)],
    )
    make_species(
        session,
        scientific_name="Tectona grandis",
        common_names=["Teak"],
        family="Lamiaceae",
        uses=["boatbuilding"],
        cites_appendix=None,
        conservation_status=None,
        distributions=[(sam, PresenceStatus.CULTIVATED, PROVENANCE_SAM)],
    )
    make_species(
        session,
        scientific_name="Dalbergia nigra",
        common_names=["Brazilian rosewood"],
        family="Fabaceae",
        uses=["furniture", "inlay"],
        cites_appendix="I",
        conservation_status="Endangered (IUCN, verify)",
        distributions=[(sam, PresenceStatus.UNKNOWN, PROVENANCE_SAM)],
    )
    session.commit()
    return sam, user


def _names_for(client: TestClient, headers: dict[str, str], region_id, query: str) -> list[str]:
    suffix = f"?{query}" if query else ""
    response = client.get(f"{_list_url(region_id)}{suffix}", headers=headers)
    assert response.status_code == 200
    return [item["scientific_name"] for item in response.json()["items"]]


def test_filters(client: TestClient, db_session: Session) -> None:
    sam, user = _seed_filter_set(db_session)
    headers = auth_headers(user)

    assert _names_for(client, headers, sam.id, "q=lami") == ["Tectona grandis"]
    assert _names_for(client, headers, sam.id, "q=teak") == ["Tectona grandis"]
    assert _names_for(client, headers, sam.id, "q=meliaceae") == ["Swietenia macrophylla"]
    assert _names_for(client, headers, sam.id, "cites_appendix=II") == ["Swietenia macrophylla"]
    assert _names_for(client, headers, sam.id, "cites_appendix=I") == ["Dalbergia nigra"]
    assert _names_for(client, headers, sam.id, "conservation_status=vulnerable") == [
        "Swietenia macrophylla"
    ]
    assert _names_for(client, headers, sam.id, "use=furniture") == [
        "Dalbergia nigra",
        "Swietenia macrophylla",
    ]
    assert _names_for(client, headers, sam.id, "use=boatbuilding") == ["Tectona grandis"]
    assert _names_for(client, headers, sam.id, "presence_status=UNKNOWN") == ["Dalbergia nigra"]
    assert _names_for(client, headers, sam.id, "presence_status=CULTIVATED") == ["Tectona grandis"]


def test_invalid_enum_filter_is_422(client: TestClient, db_session: Session) -> None:
    sam, user = _seed_filter_set(db_session)
    response = client.get(f"{_list_url(sam.id)}?cites_appendix=IV", headers=auth_headers(user))
    assert response.status_code == 422


def test_pagination(client: TestClient, db_session: Session) -> None:
    sam, user = _seed_filter_set(db_session)
    headers = auth_headers(user)

    first = client.get(f"{_list_url(sam.id)}?page=1&page_size=2", headers=headers).json()
    assert first["total"] == 3
    assert first["page"] == 1
    assert first["page_size"] == 2
    assert first["count"] == 2
    assert [item["scientific_name"] for item in first["items"]] == [
        "Dalbergia nigra",
        "Swietenia macrophylla",
    ]

    second = client.get(f"{_list_url(sam.id)}?page=2&page_size=2", headers=headers).json()
    assert [item["scientific_name"] for item in second["items"]] == ["Tectona grandis"]

    beyond = client.get(f"{_list_url(sam.id)}?page=9&page_size=2", headers=headers).json()
    assert beyond["count"] == 0
    assert beyond["items"] == []
    assert beyond["total"] == 3

    too_large = client.get(f"{_list_url(sam.id)}?page_size=101", headers=headers)
    assert too_large.status_code == 422


# ---------------------------------------------------------------------------
# Unscoped admin read (D-37)
# ---------------------------------------------------------------------------


def test_admin_list_returns_species_without_any_distribution(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    admin = make_user(db_session, roles=["admin"], region_ids=[sam.id])
    make_species(
        db_session,
        scientific_name="Swietenia macrophylla",
        distributions=[(sam, PresenceStatus.NATIVE, PROVENANCE_SAM)],
    )
    make_species(
        db_session,
        scientific_name="Unplaced species",
        distributions=[],
    )
    db_session.commit()

    response = client.get(f"{API}/admin/species", headers=auth_headers(admin))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    by_name = {item["scientific_name"]: item for item in body["items"]}
    assert by_name["Unplaced species"]["distributions"] == []
    assert by_name["Swietenia macrophylla"]["distributions"][0]["region_code"] == ("SAM-AMZ")
    assert by_name["Swietenia macrophylla"]["distributions"][0]["mode"] == "LIVE"
    assert by_name["Swietenia macrophylla"]["supply"]["status"] == "NOT_ASSESSED"
    assert by_name["Swietenia macrophylla"]["legal_eligibility"]["status"] == "NOT_ASSESSED"


def test_admin_reads_require_admin(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    specialist = make_user(db_session, roles=["specialist"], region_ids=[sam.id])
    species = make_species(db_session, scientific_name="Swietenia macrophylla")
    db_session.commit()
    headers = auth_headers(specialist)

    assert client.get(f"{API}/admin/species", headers=headers).status_code == 403
    assert client.get(f"{API}/admin/species/{species.id}", headers=headers).status_code == 403
    assert client.get(f"{API}/admin/species").status_code == 401


def test_admin_detail_lists_every_distribution_row(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    gulf = make_region(db_session, "LAT-GULF")
    admin = make_user(db_session, roles=["admin"], region_ids=[sam.id, gulf.id])
    species = make_species(
        db_session,
        scientific_name="Swietenia macrophylla",
        distributions=[
            (sam, PresenceStatus.NATIVE, PROVENANCE_SAM),
            (gulf, PresenceStatus.INTRODUCED, PROVENANCE_GULF),
        ],
    )
    db_session.commit()

    response = client.get(f"{API}/admin/species/{species.id}", headers=auth_headers(admin))
    assert response.status_code == 200
    detail = response.json()["species"]
    assert {row["region_code"] for row in detail["distributions"]} == {
        "SAM-AMZ",
        "LAT-GULF",
    }
    assert detail["distributions"][0]["status"] in {"NATIVE", "INTRODUCED"}


def test_admin_list_filters_and_pagination(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    admin = make_user(db_session, roles=["admin"], region_ids=[sam.id])
    make_species(db_session, scientific_name="Swietenia macrophylla", family="Meliaceae")
    make_species(db_session, scientific_name="Tectona grandis", family="Lamiaceae")
    db_session.commit()
    headers = auth_headers(admin)

    by_family = client.get(f"{API}/admin/species?q=lamiaceae", headers=headers)
    assert by_family.status_code == 200
    assert [item["scientific_name"] for item in by_family.json()["items"]] == ["Tectona grandis"]

    page = client.get(f"{API}/admin/species?page=2&page_size=1", headers=headers).json()
    assert page["total"] == 2
    assert page["count"] == 1
    assert page["items"][0]["scientific_name"] == "Tectona grandis"
