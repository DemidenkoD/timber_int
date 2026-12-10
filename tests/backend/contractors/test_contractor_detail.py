"""Contractor detail, scope hiding and inert external text (P1-08, C-12)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from contractors_support import (
    API,
    auth_headers,
    make_contractor,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, CoverageLevel

REPLY = '<script>alert("x")</script><img src=x onerror=alert(1)>'


def _setup(session: Session):
    region_a = make_region(session, "SAM-AMZ")
    region_b = make_region(session, "LAT-GULF")
    region_c = make_region(session, "IND-WGH")
    specialist = make_user(session, roles=["specialist"], region_ids=[region_a.id])
    outsider = make_user(session, roles=["specialist"], region_ids=[region_b.id])

    contractor = make_contractor(
        session,
        name="Belize Hardwood Partners",
        status=ApprovalStatus.APPROVED,
        coverage=[
            (region_a, CoverageLevel.PRIMARY),
            (region_c, CoverageLevel.SECONDARY),
        ],
        capabilities=["SALVAGE", "EXPORT_DOCS"],
        languages=["en-BZ", "es-MX"],
        country="Belize",
        qualifications=[
            {
                "type": "RESTRICTED_MATERIAL",
                "verified": True,
                "verified_at": "2026-12-01T00:00:00+00:00",
                "evidence_ref": "FICTIONAL-QUAL-RESTRICTED",
            }
        ],
        cooperation_history={
            "engagements": 3,
            "on_time_deliveries": 2,
            "disputes": 0,
            "note": "Fictional seed record.",
            "contact_details": {
                "email": "fictional@example.invalid",
                "phone": "+00 000 0000",
            },
            "contacts": [
                {
                    "id": str(uuid.uuid4()),
                    "channel": "EMAIL",
                    "direction": "OUTBOUND",
                    "occurred_at": datetime(2026, 12, 2, 9, tzinfo=UTC).isoformat(),
                    "summary": "Introductory fictional contact",
                    "body": REPLY,
                    "recorded_by": str(specialist.id),
                    "recorded_at": datetime(2026, 12, 2, 9, 0, tzinfo=UTC).isoformat(),
                    "untrusted": True,
                }
            ],
        },
        notes="Fictional counterparty approved for restricted-material review only.",
    )
    session.commit()
    return region_a, region_b, specialist, outsider, contractor


def test_detail_returns_full_crm_record(client, db_session: Session) -> None:
    _region_a, _region_b, specialist, _outsider, contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{contractor.id}", headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["name"] == "Belize Hardwood Partners"
    assert body["approval_status"] == "APPROVED"
    assert body["country"] == "Belize"
    assert set(body["languages"]) == {"en-BZ", "es-MX"}
    assert {(item["region_code"], item["coverage_level"]) for item in body["coverage"]} == {
        ("SAM-AMZ", "PRIMARY"),
        ("IND-WGH", "SECONDARY"),
    }
    assert {item["capability"] for item in body["capabilities"]} == {
        "EXPORT_DOCS",
        "SALVAGE",
    }
    assert all(item["verified"] for item in body["capabilities"])
    assert body["qualifications"][0]["type"] == "RESTRICTED_MATERIAL"
    assert body["contact_details"]["email"] == "fictional@example.invalid"
    assert body["cooperation_history"]["engagements"] == 3
    assert "contacts" not in body["cooperation_history"]
    assert len(body["contacts"]) == 1
    assert body["contacts"][0]["untrusted"] is True
    assert body["contacts"][0]["body"] == REPLY
    assert body["notes"].startswith("Fictional counterparty")


def test_reply_text_is_json_data_not_html(client, db_session: Session) -> None:
    _region_a, _region_b, specialist, _outsider, contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{contractor.id}", headers=auth_headers(specialist))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    # React/front-end renders the string as text; the API never serves HTML.
    assert "<script>" in response.json()["contacts"][0]["body"]


def test_unknown_contractor_is_404(client, db_session: Session) -> None:
    _region_a, _region_b, specialist, _outsider, _contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{uuid.uuid4()}", headers=auth_headers(specialist))
    assert response.status_code == 404


def test_out_of_scope_contractor_is_hidden(client, db_session: Session) -> None:
    _region_a, _region_b, _specialist, outsider, contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{contractor.id}", headers=auth_headers(outsider))
    assert response.status_code == 404
    assert "Belize Hardwood" not in response.text


def test_detail_requires_authentication(client, db_session: Session) -> None:
    *_regions, contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{contractor.id}")
    assert response.status_code == 401


def test_response_never_contains_credentials(client, db_session: Session) -> None:
    _region_a, _region_b, specialist, _outsider, contractor = _setup(db_session)
    response = client.get(f"{API}/contractors/{contractor.id}", headers=auth_headers(specialist))
    assert response.status_code == 200
    lowered = response.text.lower()
    for forbidden in ("password", "jwt_secret", "access_token", "secret"):
        assert forbidden not in lowered
