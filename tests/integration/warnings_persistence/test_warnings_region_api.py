"""``GET /api/v1/regions/{region_id}/warnings`` and provider coverage (P1-05).

Frozen contract: nested region path (D-34), ``mode`` query parameter defaulting
to ``LIVE`` (D-35), ``403`` out of scope, ``404`` unknown region, ``401``
unauthenticated. Coverage travels in the response body — there is no separate
coverage route — so the UI can state where official warnings are unavailable.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from warnings_test_support import (
    PASSWORD,
    REGION_CENTRES,
    create_box_region,
    login,
    make_batch,
    make_record,
)

from app.auth.service import seed_admin
from app.integrations.warnings.types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningCategory,
)
from app.models.enums import Mode as DbMode
from app.models.weather import WeatherAlert
from app.warnings import ingest_warning_batch

pytestmark = pytest.mark.db

API = "/api/v1"
#: Reference instant for API rows: wall clock, so freshness assertions hold.
NOW = datetime.now(UTC)


def _record(**overrides):
    values = {
        "mode": Mode.LIVE,
        "fetched_at": NOW,
        "valid_from": NOW,
        "valid_to": NOW + timedelta(hours=6),
    }
    values.update(overrides)
    return make_record(**values)


@pytest.fixture()
def api(api_client, api_factory) -> SimpleNamespace:
    with api_factory() as session:
        regions = {
            code: create_box_region(session, code, lon=lon, lat=lat)
            for code, (lon, lat) in REGION_CENTRES.items()
        }
        replay_region = create_box_region(session, "SAM-AMZ", mode=DbMode.REPLAY)
        everything = [*(region.id for region in regions.values()), replay_region.id]

        for username, region_ids in (
            ("specialist", everything),
            ("scoped", [regions["SAM-AMZ"].id]),
        ):
            user = seed_admin(
                session,
                username=username,
                password=PASSWORD,
                roles=("specialist",),
                display_name=username.title(),
            )
            user.region_ids = [str(region_id) for region_id in region_ids]
        session.commit()

    return SimpleNamespace(
        client=api_client,
        factory=api_factory,
        regions=regions,
        replay_region=replay_region,
        specialist=login(api_client, "specialist"),
        scoped=login(api_client, "scoped"),
    )


def _ingest(api, code: str = "SAM-AMZ", *, mode: Mode = Mode.LIVE, **overrides):
    record = _record(mode=mode, **overrides)
    with api.factory() as session:
        return ingest_warning_batch(
            session,
            make_batch([record], mode=mode, fetched_at=record.fetched_at),
            region_code=code,
            mode=mode,
            now=record.fetched_at,
        )


def _url(region_id) -> str:
    return f"{API}/regions/{region_id}/warnings"


def test_unauthenticated_is_401(api) -> None:
    response = api.client.get(_url(api.regions["SAM-AMZ"].id))
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_unknown_region_is_404(api) -> None:
    response = api.client.get(_url(uuid.uuid4()), headers=api.specialist)
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_malformed_region_id_is_422(api) -> None:
    response = api.client.get(f"{API}/regions/not-a-uuid/warnings", headers=api.specialist)
    assert response.status_code == 422


def test_out_of_scope_region_is_403(api) -> None:
    response = api.client.get(_url(api.regions["LAT-GULF"].id), headers=api.scoped)
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_region_of_the_other_mode_is_404(api) -> None:
    response = api.client.get(_url(api.replay_region.id), headers=api.specialist)
    assert response.status_code == 404


def test_empty_region_reports_unknown_coverage_not_all_clear(api) -> None:
    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    assert body["warnings"] == []
    assert body["coverage_state"] == "UNKNOWN"
    inmet = next(item for item in body["coverage"] if item["provider"] == "inmet")
    assert inmet["status"] == "UNKNOWN"
    assert inmet["national"] is True
    assert "no ingestion run" in inmet["reason"]
    assert "does not mean absence of hazard" in inmet["banner"]
    assert "does not mean absence of hazard" in body["coverage_banner"]
    assert {gap["country"] for gap in body["gaps"]} >= {"Peru", "Bolivia", "Colombia"}


def test_lists_official_warning_with_provenance_and_version(api) -> None:
    _ingest(api)

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    assert body["region_code"] == "SAM-AMZ"
    assert body["mode"] == "LIVE"
    assert body["coverage_state"] == "OK"
    warning = body["warnings"][0]
    assert warning["source"] == "inmet"
    assert warning["alert_kind"] == "OFFICIAL"
    assert warning["category"] == "OFFICIAL_METEOROLOGICAL"
    assert warning["source_record_id"] == "SYNTH-WARN-001"
    assert warning["severity"] == "Severe"
    assert warning["headline"] == "SYNTHETIC severe wind warning"
    assert warning["status"] == "ACTIVE"
    assert warning["mode"] == "LIVE"
    assert warning["latest_version"] == 1
    assert warning["valid_from"] == NOW.isoformat()
    assert warning["valid_to"] == (NOW + timedelta(hours=6)).isoformat()
    assert warning["fetched_at"] == NOW.isoformat()
    assert warning["partial"] is False
    assert warning["stale"] is False
    assert warning["expiry_unknown"] is False
    assert warning["state"] == "OK"
    assert warning["attribution"].startswith("INMET")


def test_missing_geometry_is_partial_but_still_listed(api) -> None:
    _ingest(api, area_geojson=None)

    warning = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()[
        "warnings"
    ][0]

    assert warning["area_geojson"] is None
    assert warning["partial"] is True
    assert warning["state"] == "PARTIAL"


def test_unknown_expiry_is_flagged(api) -> None:
    _ingest(api, valid_to=None)

    warning = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()[
        "warnings"
    ][0]

    assert warning["valid_to"] is None
    assert warning["expiry_unknown"] is True


def test_revision_raises_the_latest_version(api) -> None:
    _ingest(api)
    _ingest(api, headline="SYNTHETIC severe wind warning (revised)", severity="Extreme")

    warning = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()[
        "warnings"
    ][0]

    assert warning["latest_version"] == 2
    assert warning["status"] == "UPDATED"
    assert warning["severity"] == "Extreme"


def test_cancelled_warning_stays_visible(api) -> None:
    _ingest(api, status=AlertStatus.CANCELLED)

    warning = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()[
        "warnings"
    ][0]

    assert warning["status"] == "CANCELLED"
    assert warning["latest_version"] == 1


def test_status_filter_narrows_the_list(api) -> None:
    _ingest(api, source_record_id="SYNTH-ACTIVE")
    _ingest(api, source_record_id="SYNTH-CANCELLED", status=AlertStatus.CANCELLED)

    body = api.client.get(
        _url(api.regions["SAM-AMZ"].id),
        headers=api.specialist,
        params={"status": "CANCELLED"},
    ).json()

    assert [item["source_record_id"] for item in body["warnings"]] == ["SYNTH-CANCELLED"]


def test_live_and_replay_lists_do_not_leak(api) -> None:
    _ingest(api, mode=Mode.LIVE, headline="SYNTHETIC live warning")
    _ingest(api, mode=Mode.REPLAY, headline="SYNTHETIC replay warning")

    live = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()
    replay = api.client.get(
        _url(api.replay_region.id), headers=api.specialist, params={"mode": "REPLAY"}
    ).json()

    assert [item["headline"] for item in live["warnings"]] == ["SYNTHETIC live warning"]
    assert live["mode"] == "LIVE"
    assert [item["headline"] for item in replay["warnings"]] == ["SYNTHETIC replay warning"]
    assert replay["mode"] == "REPLAY"


def test_warning_ingested_for_one_region_matches_another_by_geometry(api) -> None:
    gulf_polygon = {
        "type": "Polygon",
        "coordinates": [
            [
                [-90.5, 17.5],
                [-89.5, 17.5],
                [-89.5, 18.5],
                [-90.5, 18.5],
                [-90.5, 17.5],
            ]
        ],
    }
    _ingest(api, area_geojson=gulf_polygon)

    by_region = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()
    by_geometry = api.client.get(_url(api.regions["LAT-GULF"].id), headers=api.specialist).json()

    assert len(by_region["warnings"]) == 1
    assert len(by_geometry["warnings"]) == 1
    assert by_geometry["warnings"][0]["source_record_id"] == "SYNTH-WARN-001"


def test_persisted_empty_object_and_geometry_collection_are_safe(api) -> None:
    """The geometry predicate must reject unusable objects, accept a collection.

    All rows are detached from the region so only the geometry branch can
    match; a JSON object without ``type`` or with an unvalidated type must never
    reach PostGIS, and a GeometryCollection must remain a usable area geometry.
    """

    collection = {
        "type": "GeometryCollection",
        "geometries": [
            {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-63.0, -6.0],
                        [-62.0, -6.0],
                        [-62.0, -5.0],
                        [-63.0, -5.0],
                        [-63.0, -6.0],
                    ]
                ],
            }
        ],
    }
    _ingest(api, source_record_id="SYNTH-EMPTY-OBJECT", area_geojson=None)
    _ingest(api, source_record_id="SYNTH-UNKNOWN-TYPE")
    _ingest(api, source_record_id="SYNTH-GEOM-COLLECTION", area_geojson=collection)

    with api.factory() as session:
        empty = session.scalars(
            select(WeatherAlert).where(WeatherAlert.source_record_id == "SYNTH-EMPTY-OBJECT")
        ).one()
        empty.region_id = None
        empty.area_geojson = {}
        unknown = session.scalars(
            select(WeatherAlert).where(WeatherAlert.source_record_id == "SYNTH-UNKNOWN-TYPE")
        ).one()
        unknown.region_id = None
        unknown.area_geojson = {"type": "Foo", "coordinates": [0, 0]}
        collection_row = session.scalars(
            select(WeatherAlert).where(WeatherAlert.source_record_id == "SYNTH-GEOM-COLLECTION")
        ).one()
        collection_row.region_id = None
        session.commit()

    response = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist)

    assert response.status_code == 200
    ids = {warning["source_record_id"] for warning in response.json()["warnings"]}
    assert "SYNTH-EMPTY-OBJECT" not in ids
    assert "SYNTH-UNKNOWN-TYPE" not in ids
    assert "SYNTH-GEOM-COLLECTION" in ids


def test_empty_successful_feed_is_unknown_not_ok(api) -> None:
    with api.factory() as session:
        ingest_warning_batch(
            session,
            make_batch([], health=FeedHealth.OK, fetched_at=NOW),
            region_code="SAM-AMZ",
            now=NOW,
        )

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    assert body["warnings"] == []
    assert body["coverage_state"] == "UNKNOWN"
    inmet = next(item for item in body["coverage"] if item["provider"] == "inmet")
    assert inmet["status"] == "UNKNOWN"
    assert inmet["records_in"] == 0
    assert "no records" in inmet["reason"]


def test_failed_feed_is_reported_as_failed(api) -> None:
    with api.factory() as session:
        ingest_warning_batch(
            session,
            make_batch([], health=FeedHealth.FAILED, fetched_at=NOW),
            region_code="SAM-AMZ",
            now=NOW,
        )

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    assert body["coverage_state"] == "FAILED"
    inmet = next(item for item in body["coverage"] if item["provider"] == "inmet")
    assert inmet["status"] == "FAILED"


def test_unknown_adapter_coverage_is_reported_as_unknown(api) -> None:
    with api.factory() as session:
        ingest_warning_batch(
            session,
            make_batch([], health=FeedHealth.UNKNOWN, fetched_at=NOW),
            region_code="SAM-AMZ",
            now=NOW,
        )

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    assert body["coverage_state"] == "UNKNOWN"


def test_stale_feed_and_warning_after_the_cadence(api) -> None:
    old = NOW - timedelta(days=2)
    _ingest(api, fetched_at=old, valid_from=old, valid_to=NOW + timedelta(hours=1))

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    inmet = next(item for item in body["coverage"] if item["provider"] == "inmet")
    assert inmet["status"] == "STALE"
    assert body["coverage_state"] == "STALE"
    assert body["warnings"][0]["stale"] is True
    assert body["warnings"][0]["state"] == "STALE"


def test_overlay_is_not_national_coverage(api) -> None:
    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    coverage = {item["provider"]: item for item in body["coverage"]}
    assert coverage["inmet"]["national"] is True
    assert coverage["gdacs"]["national"] is False
    # GDACS never fills national coverage, so the region state stays UNKNOWN.
    assert body["coverage_state"] == "UNKNOWN"


# -- Point warnings and the global overlay envelope (ADR-0018, contract §3) ---

INSIDE_SAM_POINT = {"type": "Point", "coordinates": [-62.0, -5.0]}
OUTSIDE_POINT = {"type": "Point", "coordinates": [0.0, 0.0]}


def test_overlay_envelope_counts_events_and_disjointness(api) -> None:
    _ingest(
        api,
        code=None,
        provider="gdacs",
        source_record_id="GDACS-PT-IN",
        category=WarningCategory.DISASTER_OVERLAY,
        area_geojson=INSIDE_SAM_POINT,
    )
    _ingest(
        api,
        code=None,
        provider="gdacs",
        source_record_id="GDACS-PT-OUT",
        category=WarningCategory.DISASTER_OVERLAY,
        area_geojson=OUTSIDE_POINT,
    )
    _ingest(
        api,
        code=None,
        provider="gdacs",
        source_record_id="GDACS-NO-GEOM",
        category=WarningCategory.DISASTER_OVERLAY,
        area_geojson=None,
    )

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()
    overlay = body["overlay"]

    assert overlay["provider"] == "gdacs"
    assert overlay["total"] == 3
    assert overlay["assigned_this_region"] == 1
    assert overlay["unassigned_placed"] == 1
    assert overlay["unassigned_unplaced"] == 1
    assert [event["source_record_id"] for event in overlay["events"]] == ["GDACS-PT-OUT"]
    assert overlay["events"][0]["region_id"] is None
    assert overlay["events"][0]["geometry_type"] == "Point"
    assert overlay["events_truncated"] is False
    assert "1 unassigned overlay event(s) with a location" in overlay["note"]
    assert "1 unassigned event(s) without a location" in overlay["note"]
    assert "absence of data is not an all-clear" in overlay["note"]

    warning_ids = {warning["id"] for warning in body["warnings"]}
    event_ids = {event["id"] for event in overlay["events"]}
    assert warning_ids.isdisjoint(event_ids)

    assigned = next(
        warning for warning in body["warnings"] if warning["source_record_id"] == "GDACS-PT-IN"
    )
    assert assigned["geometry_type"] == "Point"
    assert assigned["partial"] is False
    assert assigned["region_id"] == str(api.regions["SAM-AMZ"].id)

    gdacs = next(item for item in body["coverage"] if item["provider"] == "gdacs")
    assert gdacs["national"] is False
    assert gdacs["open_warnings"] == 1


def test_overlay_counts_survive_include_overlay_false(api) -> None:
    for record_id, geometry in (
        ("GDACS-F-IN", INSIDE_SAM_POINT),
        ("GDACS-F-OUT", OUTSIDE_POINT),
        ("GDACS-F-NONE", None),
    ):
        _ingest(
            api,
            code=None,
            provider="gdacs",
            source_record_id=record_id,
            category=WarningCategory.DISASTER_OVERLAY,
            area_geojson=geometry,
        )

    body = api.client.get(
        _url(api.regions["SAM-AMZ"].id),
        headers=api.specialist,
        params={"include_overlay": "false"},
    ).json()

    assert body["warnings"] == []
    overlay = body["overlay"]
    assert overlay["total"] == 3
    assert overlay["assigned_this_region"] == 1
    assert overlay["unassigned_placed"] == 1
    assert overlay["unassigned_unplaced"] == 1
    assert overlay["events"] == []
    assert overlay["events_truncated"] is False


def test_overlay_events_are_capped_and_truncated(api) -> None:
    records = []
    for index in range(101):
        valid_from = NOW + timedelta(minutes=index)
        records.append(
            make_record(
                provider="gdacs",
                source_record_id=f"GDACS-CAP-{index:03d}",
                category=WarningCategory.DISASTER_OVERLAY,
                area_geojson=OUTSIDE_POINT,
                fetched_at=NOW,
                valid_from=valid_from,
                valid_to=valid_from + timedelta(hours=6),
            )
        )
    with api.factory() as session:
        ingest_warning_batch(
            session,
            make_batch(records, source="gdacs", fetched_at=NOW),
            region_code=None,
            now=NOW,
        )

    overlay = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()[
        "overlay"
    ]

    assert overlay["total"] == 101
    assert overlay["unassigned_placed"] == 101
    assert len(overlay["events"]) == 100
    assert overlay["events_truncated"] is True
    assert overlay["events"][0]["source_record_id"] == "GDACS-CAP-100"
    assert all(event["region_id"] is None for event in overlay["events"])


def test_unassigned_point_inside_region_matches_by_geometry_not_overlay(api) -> None:
    _ingest(
        api,
        code=None,
        provider="gdacs",
        source_record_id="GDACS-GEOM-ONLY",
        category=WarningCategory.DISASTER_OVERLAY,
        area_geojson=INSIDE_SAM_POINT,
    )
    with api.factory() as session:
        row = session.scalars(
            select(WeatherAlert).where(WeatherAlert.source_record_id == "GDACS-GEOM-ONLY")
        ).one()
        row.region_id = None
        session.commit()

    body = api.client.get(_url(api.regions["SAM-AMZ"].id), headers=api.specialist).json()

    warning = next(
        item for item in body["warnings"] if item["source_record_id"] == "GDACS-GEOM-ONLY"
    )
    assert warning["region_id"] is None
    assert warning["geometry_type"] == "Point"
    assert warning["partial"] is False
    # It intersects this region, so it is a regional warning and must not be
    # double-counted in the global overlay event list.
    assert body["overlay"]["unassigned_placed"] == 1
    assert body["overlay"]["events"] == []
