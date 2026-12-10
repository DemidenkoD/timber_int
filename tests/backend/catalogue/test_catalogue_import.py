"""Curated import: dry run, validation, idempotency (P1-07, AC-05)."""

from __future__ import annotations

import json

from catalogue_support import (
    API,
    auth_headers,
    make_region,
    make_user,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.reference import (
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.system import AuditLog

SAM_CODE = "SAM-AMZ"


def _row(name: str, **overrides) -> dict:
    row = {
        "scientific_name": name,
        "common_names": ["Common name"],
        "family": "Meliaceae",
        "description": "Curated import record.",
        "uses": ["furniture"],
        "cites_appendix": "II",
        "conservation_status": "Vulnerable (IUCN, verify)",
        "source_refs": [
            {
                "source": "Kew Plants of the World Online",
                "source_url": "https://powo.science.kew.org/",
                "accessed_at": "2026-12-06",
            }
        ],
        "last_reviewed_at": "2026-12-01T00:00:00Z",
        "distributions": [
            {
                "region_code": SAM_CODE,
                "presence_status": "NATIVE",
                "source": "Kew Plants of the World Online",
                "source_url": "https://powo.science.kew.org/",
                "accessed_at": "2026-12-06",
            }
        ],
        "regulatory_references": [
            {
                "jurisdiction": "CITES",
                "restriction_type": "CITES_APPENDIX_II",
                "scope": "Informational reference.",
                "source_url": "https://cites.org/eng/app/appendices.php",
                "source_date": "2026-12-06",
                "reviewed_at": "2026-12-01T00:00:00Z",
                "applicability_status": "APPLIES",
            }
        ],
    }
    row.update(overrides)
    return row


def _setup(session: Session, roles: list[str] | None = None):
    sam = make_region(session, SAM_CODE)
    user = make_user(session, roles=roles or ["admin"], region_ids=[sam.id])
    session.commit()
    return sam, user


def _count(session: Session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_dry_run_is_default_and_writes_nothing(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "JSON", "rows": [_row("Swietenia macrophylla")]},
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["dry_run"] is True
    assert report["summary"] == {
        "rows": 1,
        "accepted": 1,
        "rejected": 0,
        "created": 1,
        "updated": 0,
        "unchanged": 0,
    }
    assert report["rows"][0]["action"] == "CREATE"
    assert report["rows"][0]["status"] == "ACCEPTED"

    assert _count(db_session, TimberSpecies) == 0
    assert _count(db_session, SpeciesDistribution) == 0
    assert _count(db_session, RegulatoryRestriction) == 0
    assert _count(db_session, AuditLog) == 0


def test_dry_run_reports_every_rejected_row(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    coordinate_row = _row("Coordinate row")
    coordinate_row["distributions"][0]["latitude"] = 0.5

    response = client.post(
        f"{API}/admin/species/import",
        json={
            "format": "JSON",
            "rows": [
                {},
                _row("Unknown enum", cites_appendix="IV"),
                coordinate_row,
                _row("Duplicate species"),
                _row("Duplicate species"),
            ],
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["summary"]["accepted"] == 1
    assert report["summary"]["rejected"] == 4
    by_row = {item["row"]: item for item in report["rows"]}

    assert by_row[1]["status"] == "REJECTED"
    assert "scientific_name" in by_row[1]["reason"]
    assert by_row[2]["status"] == "REJECTED"
    assert "cites_appendix" in by_row[2]["reason"]
    assert by_row[3]["status"] == "REJECTED"
    assert "not permitted" in by_row[3]["reason"]
    assert by_row[4]["status"] == "ACCEPTED"
    assert by_row[4]["action"] == "CREATE"
    assert by_row[5]["status"] == "REJECTED"
    assert "duplicate scientific_name" in by_row[5]["reason"]

    assert _count(db_session, TimberSpecies) == 0
    assert _count(db_session, AuditLog) == 0


def test_real_import_creates_then_is_idempotent(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    payload = {
        "format": "JSON",
        "dry_run": False,
        "rows": [
            _row("Swietenia macrophylla"),
            _row("Tectona grandis", cites_appendix=None),
        ],
    }
    headers = auth_headers(user)

    first = client.post(f"{API}/admin/species/import", json=payload, headers=headers)
    assert first.status_code == 200, first.text
    summary = first.json()["summary"]
    assert summary["created"] == 2
    assert summary["accepted"] == 2
    assert _count(db_session, TimberSpecies) == 2
    assert _count(db_session, SpeciesDistribution) == 2
    assert _count(db_session, RegulatoryRestriction) == 2

    import_audits = list(
        db_session.scalars(select(AuditLog).where(AuditLog.action == "catalogue.imported"))
    )
    assert len(import_audits) == 1
    assert import_audits[0].after["created"] == 2
    assert import_audits[0].entity_id is None
    assert SAM_CODE in import_audits[0].after["region_codes"]

    second = client.post(f"{API}/admin/species/import", json=payload, headers=headers)
    assert second.status_code == 200, second.text
    summary = second.json()["summary"]
    assert summary["created"] == 0
    assert summary["updated"] == 0
    assert summary["unchanged"] == 2

    assert _count(db_session, TimberSpecies) == 2
    assert _count(db_session, SpeciesDistribution) == 2
    assert _count(db_session, RegulatoryRestriction) == 2
    assert db_session.scalar(select(func.count()).select_from(SpeciesDistribution)) == 2


def test_real_import_with_any_invalid_row_writes_nothing(
    client: TestClient, db_session: Session
) -> None:
    _sam, user = _setup(db_session)
    response = client.post(
        f"{API}/admin/species/import",
        json={
            "format": "JSON",
            "dry_run": False,
            "rows": [
                _row("Swietenia macrophylla"),
                _row("Bad enum", presence_status="EVERYWHERE"),
            ],
        },
        headers=auth_headers(user),
    )
    # ``presence_status`` at row level is not a known field, so this row is
    # rejected by extra="forbid"; either way a real import writes nothing.
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert _count(db_session, TimberSpecies) == 0
    assert _count(db_session, AuditLog) == 0


def test_csv_dry_run_and_real_import_are_idempotent(
    client: TestClient, db_session: Session
) -> None:
    _sam, user = _setup(db_session)
    csv_text = (
        "scientific_name,common_names,family,uses,cites_appendix,"
        "region_code,presence_status,distribution_source,"
        "distribution_source_url,distribution_accessed_at,"
        "jurisdiction,restriction_type,source_date\n"
        "Aquilaria malaccensis,Agarwood;Eaglewood,Thymelaeaceae,"
        "furniture;perfumery,II,SAM-AMZ,NATIVE,"
        "Kew Plants of the World Online,https://powo.science.kew.org/,"
        "2026-12-06,CITES,CITES_APPENDIX_II,2026-12-06\n"
    )
    headers = auth_headers(user)

    dry = client.post(
        f"{API}/admin/species/import",
        json={"format": "CSV", "csv": csv_text},
        headers=headers,
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] is True
    assert dry.json()["summary"]["accepted"] == 1
    assert _count(db_session, TimberSpecies) == 0

    real = client.post(
        f"{API}/admin/species/import",
        json={"format": "CSV", "csv": csv_text, "dry_run": False},
        headers=headers,
    )
    assert real.status_code == 200, real.text
    assert real.json()["summary"]["created"] == 1

    again = client.post(
        f"{API}/admin/species/import",
        json={"format": "CSV", "csv": csv_text, "dry_run": False},
        headers=headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()["summary"]["unchanged"] == 1

    assert _count(db_session, TimberSpecies) == 1
    species = db_session.scalar(select(TimberSpecies))
    assert species is not None
    assert species.common_names == ["Agarwood", "Eaglewood"]
    assert species.uses == ["furniture", "perfumery"]


def test_csv_coordinate_column_is_rejected(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    csv_text = (
        "scientific_name,region_code,presence_status,latitude\n"
        "Swietenia macrophylla,SAM-AMZ,NATIVE,0.5\n"
    )
    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "CSV", "csv": csv_text},
        headers=auth_headers(user),
    )
    assert response.status_code == 422
    assert _count(db_session, TimberSpecies) == 0


def test_import_unknown_region_code_is_a_row_rejection(
    client: TestClient, db_session: Session
) -> None:
    _sam, user = _setup(db_session)
    row = _row("Swietenia macrophylla")
    row["distributions"][0]["region_code"] = "ATL-XXX"

    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "JSON", "rows": [row]},
        headers=auth_headers(user),
    )
    assert response.status_code == 200
    report = response.json()
    assert report["rows"][0]["status"] == "REJECTED"
    assert "unknown region" in report["rows"][0]["reason"]
    assert _count(db_session, TimberSpecies) == 0


def test_import_out_of_scope_region_is_403(client: TestClient, db_session: Session) -> None:
    sam = make_region(db_session, SAM_CODE)
    gulf = make_region(db_session, "LAT-GULF")
    user = make_user(db_session, roles=["admin"], region_ids=[sam.id])
    db_session.commit()
    row = _row("Swietenia macrophylla")
    row["distributions"][0]["region_code"] = gulf.code

    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "JSON", "dry_run": False, "rows": [row]},
        headers=auth_headers(user),
    )
    assert response.status_code == 403
    assert _count(db_session, TimberSpecies) == 0


def test_import_is_manager_or_admin_only(client: TestClient, db_session: Session) -> None:
    sam, specialist = _setup(db_session, roles=["specialist"])
    payload = {"format": "JSON", "rows": [_row("Swietenia macrophylla")]}

    specialist_response = client.post(
        f"{API}/admin/species/import", json=payload, headers=auth_headers(specialist)
    )
    assert specialist_response.status_code == 403

    manager = make_user(db_session, roles=["manager"], region_ids=[sam.id])
    db_session.commit()
    manager_response = client.post(
        f"{API}/admin/species/import", json=payload, headers=auth_headers(manager)
    )
    assert manager_response.status_code == 200

    assert client.post(f"{API}/admin/species/import", json=payload).status_code == 401


def test_import_audit_contains_no_free_text(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    row = _row("Swietenia macrophylla")
    row["description"] = "SECRET-IMPORT-DESCRIPTION"
    row["regulatory_references"][0]["scope"] = "SECRET-IMPORT-SCOPE"

    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "JSON", "dry_run": False, "rows": [row]},
        headers=auth_headers(user),
    )
    assert response.status_code == 200

    audit = db_session.scalar(select(AuditLog).where(AuditLog.action == "catalogue.imported"))
    assert audit is not None
    dumped = json.dumps(audit.after)
    assert "SECRET-IMPORT-DESCRIPTION" not in dumped
    assert "SECRET-IMPORT-SCOPE" not in dumped


def test_import_rejects_unknown_json_fields(client: TestClient, db_session: Session) -> None:
    _sam, user = _setup(db_session)
    row = _row("Swietenia macrophylla")
    row["occurrence_points"] = [{"lat": 0.5, "lon": -60.2}]

    response = client.post(
        f"{API}/admin/species/import",
        json={"format": "JSON", "rows": [row]},
        headers=auth_headers(user),
    )
    assert response.status_code == 200
    assert response.json()["rows"][0]["status"] == "REJECTED"
    assert "not permitted" in response.json()["rows"][0]["reason"]
