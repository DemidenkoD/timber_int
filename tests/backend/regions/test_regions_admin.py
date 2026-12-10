"""Admin CRUD: role enforcement, validation, conflicts and audit rows."""

from __future__ import annotations

import json
import uuid

import pytest
from region_support import (
    API,
    audit_count,
    box_geometry,
    latest_audit,
)

from app.models.reference import Region

VALID_GEOMETRY = box_geometry(-55.0, -10.0)


def region_payload(**overrides):
    payload = {
        "code": "TST-NEW",
        "name": "Test Region",
        "level": "REGION",
        "timezone": "America/Manaus",
        "active": True,
        "geometry": VALID_GEOMETRY,
    }
    payload.update(overrides)
    return payload


def test_non_admin_cannot_create_region(client, specialist_headers, db):
    response = client.post(
        f"{API}/admin/regions", json=region_payload(), headers=specialist_headers
    )

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
    db.expire_all()
    assert db.query(Region).filter(Region.code == "TST-NEW").one_or_none() is None
    assert audit_count(db, action="region.created") == 0


def test_non_admin_cannot_patch_region_or_points(client, specialist_headers, regions, db):
    region = regions["SAM-AMZ"]
    original_name = region.name
    region_response = client.patch(
        f"{API}/admin/regions/{region.id}",
        json={"name": "Hijacked"},
        headers=specialist_headers,
    )
    point_response = client.post(
        f"{API}/admin/regions/{region.id}/points",
        json={"name": "Hijacked Point", "lat": 0, "lon": 0},
        headers=specialist_headers,
    )

    assert region_response.status_code == 403
    assert point_response.status_code == 403
    db.expire_all()
    assert db.get(Region, region.id).name == original_name


def test_admin_create_writes_exactly_one_audit_row_without_secrets(client, admin_headers, db):
    response = client.post(f"{API}/admin/regions", json=region_payload(), headers=admin_headers)

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["code"] == "TST-NEW"
    assert payload["mode"] == "LIVE"
    assert payload["geometry"]["type"] == "MultiPolygon"
    assert audit_count(db, action="region.created") == 1

    audit = latest_audit(db, action="region.created")
    assert str(audit.entity_id) == payload["id"]
    assert audit.actor_id is not None
    assert audit.request_id and audit.request_id != "-"
    assert audit.before is None
    assert audit.after["code"] == "TST-NEW"
    assert audit.after["geometry"]["polygon_count"] == 1

    serialised = json.dumps({"before": audit.before, "after": audit.after}).lower()
    for secret in ("password", "secret", "token", "api_key", "authorization"):
        assert secret not in serialised


def test_duplicate_region_code_is_a_conflict_and_not_audited(client, admin_headers, db):
    first = client.post(f"{API}/admin/regions", json=region_payload(), headers=admin_headers)
    assert first.status_code == 201, first.text

    duplicate = client.post(f"{API}/admin/regions", json=region_payload(), headers=admin_headers)

    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"
    assert audit_count(db, action="region.created") == 1


def test_admin_patch_updates_fields_and_audits_before_and_after(client, admin_headers, regions, db):
    region = regions["CHN-YUN"]
    original_name = region.name

    response = client.patch(
        f"{API}/admin/regions/{region.id}",
        json={
            "name": "China — Yunnan only",
            "timezone": "Asia/Shanghai",
            "active": False,
        },
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["name"] == "China — Yunnan only"
    assert payload["timezone"] == "Asia/Shanghai"
    assert payload["active"] is False
    assert audit_count(db, action="region.updated") == 1

    audit = latest_audit(db, action="region.updated")
    assert audit.before["name"] == original_name
    assert audit.after["name"] == "China — Yunnan only"
    assert audit.before["active"] is True
    assert audit.after["active"] is False


def test_patch_geometry_replaces_geometry_and_keeps_srid_4326(client, admin_headers, regions):
    region = regions["IND-WGH"]
    geometry = box_geometry(78.0, 18.0, half=1.0)

    response = client.patch(
        f"{API}/admin/regions/{region.id}",
        json={"geometry": geometry},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["bbox"] == pytest.approx([77.0, 17.0, 79.0, 19.0])
    assert payload["centroid"]["lat"] == pytest.approx(18.0, abs=0.01)


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        {"type": "MultiPolygon", "coordinates": []},
        {
            "type": "MultiPolygon",
            "coordinates": [[[[0, 0], [200, 0], [200, 1], [0, 0]]]],
        },
        {
            "type": "MultiPolygon",
            "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 1]]]],
        },
    ],
)
def test_invalid_geometry_is_rejected_with_422(client, admin_headers, geometry):
    response = client.post(
        f"{API}/admin/regions",
        json=region_payload(geometry=geometry),
        headers=admin_headers,
    )

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_replay_region_creation_is_refused(client, admin_headers):
    response = client.post(
        f"{API}/admin/regions",
        json=region_payload(mode="REPLAY"),
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"


def test_patch_unknown_region_is_not_found(client, admin_headers):
    response = client.patch(
        f"{API}/admin/regions/{uuid.uuid4()}",
        json={"name": "Nope"},
        headers=admin_headers,
    )

    assert response.status_code == 404


def test_admin_can_create_and_update_monitoring_points(client, admin_headers, regions, db):
    region = regions["SEA-ISL"]

    created = client.post(
        f"{API}/admin/regions/{region.id}/points",
        json={"name": "Singapore", "lat": 1.35, "lon": 103.82, "timezone": "Asia/Singapore"},
        headers=admin_headers,
    )

    assert created.status_code == 201, created.text
    point = created.json()
    assert point["name"] == "Singapore"
    assert point["lat"] == pytest.approx(1.35)
    assert audit_count(db, action="monitoring_point.created") == 1

    updated = client.patch(
        f"{API}/admin/points/{point['id']}",
        json={"active": False, "lat": 1.36},
        headers=admin_headers,
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["active"] is False
    assert updated.json()["lat"] == pytest.approx(1.36)
    assert audit_count(db, action="monitoring_point.updated") == 1


def test_duplicate_point_name_in_region_is_a_conflict(client, admin_headers, regions):
    region = regions["SEA-ISL"]
    payload = {"name": "New Point", "lat": 0.0, "lon": 100.0}

    first = client.post(
        f"{API}/admin/regions/{region.id}/points", json=payload, headers=admin_headers
    )
    second = client.post(
        f"{API}/admin/regions/{region.id}/points", json=payload, headers=admin_headers
    )

    assert first.status_code == 201
    assert second.status_code == 409


def test_point_coordinates_out_of_range_are_rejected(client, admin_headers, regions):
    response = client.post(
        f"{API}/admin/regions/{regions['SEA-ISL'].id}/points",
        json={"name": "Bad", "lat": 95.0, "lon": 100.0},
        headers=admin_headers,
    )

    assert response.status_code == 422


def test_empty_patch_is_rejected(client, admin_headers, regions):
    response = client.patch(
        f"{API}/admin/regions/{regions['SAM-AMZ'].id}",
        json={},
        headers=admin_headers,
    )

    assert response.status_code == 422
