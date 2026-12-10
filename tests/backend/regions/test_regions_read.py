"""Read API: scoping, authorization, geometry labelling and freshness."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from region_support import API, SEEDED_REGIONS

from app.models.enums import IngestionStatus, Mode
from app.models.reference import MonitoringPoint
from app.models.weather import IngestionRun, WeatherForecast


def _codes(payload: list[dict]) -> list[str]:
    return [row["code"] for row in payload]


def test_unrestricted_principal_sees_all_five_seeded_regions(client, admin_headers):
    response = client.get(f"{API}/regions", headers=admin_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload) == 5
    assert _codes(payload) == sorted(code for code, *_ in SEEDED_REGIONS)


def test_scoped_principal_only_sees_permitted_regions(client, scoped_headers):
    response = client.get(f"{API}/regions", headers=scoped_headers)

    assert response.status_code == 200, response.text
    assert _codes(response.json()) == ["SAM-AMZ"]


def test_empty_scope_is_an_explicit_empty_list(client, empty_scope_headers):
    response = client.get(f"{API}/regions", headers=empty_scope_headers)

    assert response.status_code == 200, response.text
    assert response.json() == []


@pytest.mark.parametrize(
    "path",
    ["/regions", "/regions/{region_id}", "/regions/{region_id}/points"],
)
def test_read_endpoints_require_a_token(client, regions, path):
    region_id = regions["SAM-AMZ"].id
    response = client.get(f"{API}{path.format(region_id=region_id)}")

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_authenticated_user_without_a_matrix_role_is_denied(client, make_user, login, db):
    user = make_user(username="norole", roles=("specialist",))
    user.roles = []
    db.commit()

    response = client.get(f"{API}/regions", headers=login("norole"))

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_detail_outside_scope_is_forbidden(client, scoped_headers, regions):
    response = client.get(f"{API}/regions/{regions['LAT-GULF'].id}", headers=scoped_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_unknown_detail_is_not_found(client, admin_headers):
    response = client.get(f"{API}/regions/{uuid.uuid4()}", headers=admin_headers)

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_detail_labels_geometry_as_an_operational_approximation(client, admin_headers, regions):
    response = client.get(f"{API}/regions/{regions['SAM-AMZ'].id}", headers=admin_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["id"] == str(regions["SAM-AMZ"].id)
    assert payload["code"] == "SAM-AMZ"
    assert payload["level"] == "REGION"
    assert payload["timezone"] == "UTC"
    assert payload["active"] is True
    assert payload["mode"] == "LIVE"
    assert payload["geometry"]["type"] == "MultiPolygon"
    assert payload["geometry_is_approximation"] is True
    assert "operational approximation" in payload["geometry_note"].lower()
    assert len(payload["bbox"]) == 4
    assert payload["bbox"][2] > payload["bbox"][0]
    assert payload["centroid"]["lon"] == pytest.approx(-62.0, abs=0.01)
    assert payload["centroid"]["lat"] == pytest.approx(-5.0, abs=0.01)


def test_replay_mode_does_not_return_live_regions(client, admin_headers):
    response = client.get(f"{API}/regions", params={"mode": "REPLAY"}, headers=admin_headers)

    assert response.status_code == 200, response.text
    assert response.json() == []


def test_point_list_outside_scope_is_forbidden(client, scoped_headers, regions):
    response = client.get(f"{API}/regions/{regions['IND-WGH'].id}/points", headers=scoped_headers)

    assert response.status_code == 403


def test_points_expose_coordinates_and_freshness_only(client, admin_headers, regions):
    response = client.get(f"{API}/regions/{regions['SAM-AMZ'].id}/points", headers=admin_headers)

    assert response.status_code == 200, response.text
    points = response.json()
    assert len(points) == 6
    assert [point["name"] for point in points] == [
        "Belém",
        "Iquitos",
        "Leticia",
        "Manaus",
        "Porto Velho",
        "Pucallpa",
    ]
    manaus = next(point for point in points if point["name"] == "Manaus")
    assert manaus["lat"] == pytest.approx(-3.10)
    assert manaus["lon"] == pytest.approx(-60.02)
    assert manaus["freshness"] == "UNKNOWN"
    assert manaus["data_state"] == "NO_DATA"
    assert manaus["last_fetched_at"] is None
    # No invented weather values: only provenance/freshness keys are present.
    forbidden = {"temperature_c", "wind_speed_kmh", "wind_gust_kmh", "precipitation_mm"}
    assert forbidden.isdisjoint(manaus)


def _forecast(db, point, *, fetched_at: datetime, provider: str = "open-meteo") -> None:
    run = IngestionRun(
        provider=provider,
        started_at=fetched_at,
        finished_at=fetched_at,
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
        mode=Mode.LIVE,
    )
    db.add(run)
    db.flush()
    db.add(
        WeatherForecast(
            point_id=point.id,
            provider=provider,
            source_record_id=f"{point.name}-{provider}",
            fetched_at=fetched_at,
            valid_from=fetched_at,
            valid_to=fetched_at + timedelta(hours=1),
            raw_json=None,
            ingestion_run_id=run.id,
            mode=Mode.LIVE,
        )
    )
    db.commit()


def test_point_freshness_reports_fresh_and_stale_without_weather_values(
    client, admin_headers, regions, db
):
    points = list(
        db.query(MonitoringPoint).filter(MonitoringPoint.region_id == regions["SAM-AMZ"].id).all()
    )
    by_name = {point.name: point for point in points}
    now = datetime.now(UTC)
    _forecast(db, by_name["Manaus"], fetched_at=now)
    _forecast(db, by_name["Belém"], fetched_at=now - timedelta(hours=5))

    response = client.get(f"{API}/regions/{regions['SAM-AMZ'].id}/points", headers=admin_headers)

    assert response.status_code == 200, response.text
    payload = {point["name"]: point for point in response.json()}
    assert payload["Manaus"]["freshness"] == "FRESH"
    assert payload["Manaus"]["data_state"] == "PRESENT"
    assert payload["Manaus"]["provider"] == "open-meteo"
    assert payload["Manaus"]["last_fetched_at"] is not None
    assert payload["Belém"]["freshness"] == "STALE"
    assert payload["Iquitos"]["freshness"] == "UNKNOWN"
    assert "temperature_c" not in payload["Manaus"]
