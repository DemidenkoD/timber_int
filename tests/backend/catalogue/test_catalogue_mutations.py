"""Catalogue mutations, authorization and audit (P1-07, C-06, C-13)."""

from __future__ import annotations

import json
import uuid

from catalogue_support import (
    API,
    PROVENANCE_SAM,
    audit_rows,
    auth_headers,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import PresenceStatus
from app.models.reference import (
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)

SECRET_DESCRIPTION = "SECRET-DESCRIPTION-MARKER"
SECRET_NOTE = "SECRET-NOTE-MARKER"
SECRET_SCOPE = "SECRET-SCOPE-MARKER"


def _create_payload(region_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "scientific_name": "Tectona grandis",
        "common_names": ["Teak"],
        "family": "Lamiaceae",
        "description": SECRET_DESCRIPTION,
        "uses": ["boatbuilding", "furniture"],
        "cites_appendix": None,
        "conservation_status": "Least Concern (verify)",
        "source_refs": [
            {
                "source": "Kew Plants of the World Online",
                "source_url": "https://powo.science.kew.org/",
                "accessed_at": "2026-12-06",
                "note": SECRET_NOTE,
            }
        ],
        "last_reviewed_at": "2026-12-01T00:00:00Z",
        "distributions": [
            {
                "region_id": str(region_id),
                "presence_status": "NATIVE",
                "source": "Kew Plants of the World Online",
                "source_url": "https://powo.science.kew.org/",
                "accessed_at": "2026-12-06",
                "note": SECRET_NOTE,
            }
        ],
        "regulatory_references": [
            {
                "jurisdiction": "CITES",
                "restriction_type": "CITES_APPENDIX_II",
                "scope": SECRET_SCOPE,
                "source_url": "https://cites.org/eng/app/appendices.php",
                "source_date": "2026-12-06",
                "reviewed_at": "2026-12-01T00:00:00Z",
                "applicability_status": "UNKNOWN",
            }
        ],
    }
    payload.update(overrides)
    return payload


def _operator(session: Session, roles: list[str], region_ids):
    user = make_user(session, roles=roles, region_ids=region_ids)
    session.commit()
    return user


def test_create_requires_authentication(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    db_session.commit()
    assert client.post(f"{API}/admin/species", json=_create_payload(sam.id)).status_code == 401


def test_specialist_can_create_and_audit_is_written_once(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    specialist = _operator(db_session, ["specialist"], [sam.id])

    response = client.post(
        f"{API}/admin/species",
        json=_create_payload(sam.id),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    species_id = uuid.UUID(body["id"])
    assert body["distribution_region_ids"] == [str(sam.id)]
    assert body["regulatory_reference_count"] == 1

    detail = client.get(
        f"{API}/regions/{sam.id}/species/{species_id}",
        headers=auth_headers(specialist),
    ).json()["species"]
    assert detail["scientific_name"] == "Tectona grandis"
    assert detail["cites_appendix"] is None
    assert detail["presence"]["status"] == "NATIVE"
    assert detail["presence"]["source_url"] == "https://powo.science.kew.org/"
    assert detail["regulatory_references"][0]["applicability_status"] == "UNKNOWN"

    rows = audit_rows(db_session, species_id)
    assert len(rows) == 1
    assert rows[0].action == "catalogue.species_created"
    assert rows[0].actor_id == specialist.id
    assert rows[0].request_id
    assert rows[0].before is None
    stored = json.dumps(rows[0].after)
    assert rows[0].after["scientific_name"] == "Tectona grandis"
    # Audit summaries never copy free text or notes.
    for marker in (SECRET_DESCRIPTION, SECRET_NOTE, SECRET_SCOPE):
        assert marker not in stored


def test_create_duplicate_scientific_name_is_409(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    make_species(db_session, scientific_name="Tectona grandis")
    user = _operator(db_session, ["admin"], [sam.id])

    response = client.post(
        f"{API}/admin/species",
        json=_create_payload(sam.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"


def test_create_with_out_of_scope_distribution_is_403_and_writes_nothing(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    gulf = make_region(db_session, "LAT-GULF")
    user = _operator(db_session, ["specialist"], [sam.id])

    response = client.post(
        f"{API}/admin/species",
        json=_create_payload(gulf.id),
        headers=auth_headers(user),
    )
    assert response.status_code == 403
    assert db_session.scalar(select(func.count()).select_from(TimberSpecies)) == 0


def test_create_with_coordinate_fields_is_rejected(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    user = _operator(db_session, ["admin"], [sam.id])
    headers = auth_headers(user)

    top_level = _create_payload(sam.id, lat=0.5, lon=-60.2)
    assert client.post(f"{API}/admin/species", json=top_level, headers=headers).status_code == 422

    nested = _create_payload(sam.id)
    nested["distributions"][0]["latitude"] = 0.5
    assert client.post(f"{API}/admin/species", json=nested, headers=headers).status_code == 422

    provenance = _create_payload(sam.id)
    provenance["distributions"][0]["provenance"] = {"coordinates": [0.5, -60.2]}
    assert client.post(f"{API}/admin/species", json=provenance, headers=headers).status_code == 422
    assert db_session.scalar(select(func.count()).select_from(TimberSpecies)) == 0


def test_patch_updates_fields_and_replaces_children(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    gulf = make_region(db_session, "LAT-GULF")
    user = _operator(db_session, ["manager"], [sam.id, gulf.id])
    species = make_species(
        db_session,
        scientific_name="Swietenia macrophylla",
        distributions=[
            (sam, PresenceStatus.NATIVE, PROVENANCE_SAM),
            (gulf, PresenceStatus.NATIVE, PROVENANCE_SAM),
        ],
    )
    db_session.commit()

    response = client.patch(
        f"{API}/admin/species/{species.id}",
        json={
            "description": "Updated description",
            "conservation_status": None,
            "uses": None,
            "distributions": [
                {
                    "region_id": str(sam.id),
                    "presence_status": "CULTIVATED",
                    "source": "Curated update",
                    "accessed_at": "2026-12-06",
                }
            ],
            "regulatory_references": [
                {
                    "jurisdiction": "Brazil",
                    "restriction_type": "NATIONAL_PERMIT",
                    "source_date": "2026-12-06",
                    "applicability_status": "POSSIBLY_APPLIES",
                }
            ],
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    assert response.json()["distribution_region_ids"] == [str(sam.id)]
    assert response.json()["regulatory_reference_count"] == 1

    detail = client.get(
        f"{API}/regions/{sam.id}/species/{species.id}",
        headers=auth_headers(user),
    ).json()["species"]
    assert detail["description"] == "Updated description"
    assert detail["conservation_status"] is None
    assert detail["uses"] == []
    assert detail["presence"]["status"] == "CULTIVATED"
    assert detail["presence"]["source"] == "Curated update"
    assert [ref["jurisdiction"] for ref in detail["regulatory_references"]] == ["Brazil"]

    gulf_detail = client.get(
        f"{API}/regions/{gulf.id}/species/{species.id}",
        headers=auth_headers(user),
    ).json()["species"]
    assert gulf_detail["presence"]["recorded"] is False
    assert gulf_detail["presence"]["status"] == "UNKNOWN"

    rows = audit_rows(db_session, species.id)
    assert [row.action for row in rows] == ["catalogue.species_updated"]


def test_patch_duplicate_name_is_409(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    user = _operator(db_session, ["specialist"], [sam.id])
    make_species(db_session, scientific_name="Tectona grandis")
    species = make_species(db_session, scientific_name="Swietenia macrophylla")
    db_session.commit()

    response = client.patch(
        f"{API}/admin/species/{species.id}",
        json={"scientific_name": "Tectona grandis"},
        headers=auth_headers(user),
    )
    assert response.status_code == 409


def test_patch_out_of_scope_distribution_is_403_and_leaves_record(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    gulf = make_region(db_session, "LAT-GULF")
    user = _operator(db_session, ["specialist"], [sam.id])
    species = make_species(
        db_session,
        scientific_name="Swietenia macrophylla",
        distributions=[(sam, PresenceStatus.NATIVE, PROVENANCE_SAM)],
    )
    db_session.commit()

    response = client.patch(
        f"{API}/admin/species/{species.id}",
        json={
            "distributions": [
                {
                    "region_id": str(gulf.id),
                    "presence_status": "NATIVE",
                    "source": "Curated update",
                }
            ]
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 403

    detail = client.get(
        f"{API}/regions/{sam.id}/species/{species.id}",
        headers=auth_headers(user),
    ).json()["species"]
    assert detail["presence"]["status"] == "NATIVE"
    assert detail["presence"]["recorded"] is True
    assert audit_rows(db_session, species.id) == []


def test_patch_unknown_species_is_404(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    user = _operator(db_session, ["admin"], [sam.id])
    response = client.patch(
        f"{API}/admin/species/{uuid.uuid4()}",
        json={"family": "Meliaceae"},
        headers=auth_headers(user),
    )
    assert response.status_code == 404


def test_delete_requires_admin(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    species = make_species(db_session, scientific_name="Swietenia macrophylla")
    specialist = _operator(db_session, ["specialist"], [sam.id])
    manager = _operator(db_session, ["manager"], [sam.id])

    for user in (specialist, manager):
        response = client.delete(f"{API}/admin/species/{species.id}", headers=auth_headers(user))
        assert response.status_code == 403

    assert client.delete(f"{API}/admin/species/{species.id}").status_code == 401


def test_admin_delete_removes_children_and_audits_once(
    client: TestClient, db_session: Session
) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    admin = _operator(db_session, ["admin"], [sam.id])
    species = make_species(
        db_session,
        scientific_name="Swietenia macrophylla",
        distributions=[(sam, PresenceStatus.NATIVE, PROVENANCE_SAM)],
        restrictions=[{"jurisdiction": "CITES"}],
    )
    db_session.commit()

    response = client.delete(f"{API}/admin/species/{species.id}", headers=auth_headers(admin))
    assert response.status_code == 200
    assert response.json()["deleted"] is True

    assert (
        client.get(
            f"{API}/regions/{sam.id}/species/{species.id}",
            headers=auth_headers(admin),
        ).status_code
        == 404
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(SpeciesDistribution)
            .where(SpeciesDistribution.species_id == species.id)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(RegulatoryRestriction)
            .where(RegulatoryRestriction.species_id == species.id)
        )
        == 0
    )

    rows = audit_rows(db_session, species.id)
    assert [row.action for row in rows] == ["catalogue.species_deleted"]
    assert rows[0].after is None
    assert rows[0].before["scientific_name"] == "Swietenia macrophylla"


def test_delete_with_dependent_stockpile_is_409(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, "SAM-AMZ")
    admin = _operator(db_session, ["admin"], [sam.id])
    species = make_species(db_session, scientific_name="Swietenia macrophylla")
    make_stockpile(db_session, species=species)
    db_session.commit()

    response = client.delete(f"{API}/admin/species/{species.id}", headers=auth_headers(admin))
    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"
    assert (
        client.get(
            f"{API}/regions/{sam.id}/species/{species.id}",
            headers=auth_headers(admin),
        ).status_code
        == 200
    )
    assert audit_rows(db_session, species.id) == []
