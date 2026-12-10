"""Fixture-backed adapter contract tests for all six P0 warning providers."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from warnings_helpers import (
    FETCHED_AT,
    FakeClock,
    fetch_twice_with_handler,
    fetch_with_handler,
    fixture_payload,
    json_response,
    text_response,
)

from app.integrations.warnings import (
    AlertStatus,
    CmaWmoWarningProvider,
    GdacsWarningProvider,
    InmetWarningProvider,
    MalaysiaMetWarningProvider,
    NdmaSachetWarningProvider,
    SlidingWindowRateLimiter,
    SmnMexicoWarningProvider,
)


def _json_payload(name: str) -> object:
    return json.loads(fixture_payload(name))


# -- INMET -------------------------------------------------------------------


def test_inmet_request_and_mapping() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return json_response(_json_payload("inmet_active.json"))

    batch = fetch_with_handler(InmetWarningProvider, handler, "SAM-AMZ")

    assert len(seen) == 1
    assert seen[0].url.path == "/avisos/ativos"
    assert seen[0].headers["accept"] == "application/json"
    assert batch.attribution.startswith("INMET")
    assert batch.health.value == "PARTIAL"
    assert len(batch.records) == 3

    first = batch.records[0]
    assert first.source_record_id == "urn:oid:2.49.0.0.76.0.2026.90001.1"
    assert first.alert_type == "Tempestade"
    assert first.severity == "Moderate"
    assert first.language == "pt-BR"
    assert first.status is AlertStatus.ACTIVE
    assert first.area_geojson is not None
    assert first.valid_from.isoformat() == "2026-12-06T03:01:00+00:00"

    second = batch.records[1]
    assert second.area_geojson is None
    assert second.severity == "Severe"
    assert second.status is AlertStatus.UPDATED

    third = batch.records[2]
    assert third.status is AlertStatus.EXPIRED
    assert third.severity == "Extreme"


def test_inmet_malformed_item_does_not_abort_batch() -> None:
    payload = _json_payload("inmet_active.json")
    assert isinstance(payload, dict)
    payload["hoje"].append({"descricao": "missing identifier"})

    batch = fetch_with_handler(
        InmetWarningProvider,
        lambda _request: json_response(payload),
        "SAM-AMZ",
    )

    assert len(batch.records) == 3
    assert any(error.code == "missing_identifier" for error in batch.errors)
    assert batch.health.value == "PARTIAL"


def test_inmet_invalid_json_is_failed() -> None:
    batch = fetch_with_handler(
        InmetWarningProvider,
        lambda _request: text_response("{not json"),
        "SAM-AMZ",
    )

    assert batch.records == ()
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "invalid_json"


def test_inmet_400_is_not_retried() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400)

    batch = fetch_with_handler(InmetWarningProvider, handler, "SAM-AMZ")

    assert calls["count"] == 1
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "http_400"


def test_inmet_500_is_retried_then_succeeds() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500)
        return json_response(_json_payload("inmet_active.json"))

    batch = fetch_with_handler(InmetWarningProvider, handler, "SAM-AMZ")

    assert calls["count"] == 2
    assert len(batch.records) == 3
    assert batch.requests_made == 2


def test_inmet_conditional_get_returns_not_modified() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return json_response(
                _json_payload("inmet_active.json"),
                headers={"etag": '"inmet-v1"'},
            )
        assert request.headers.get("if-none-match") == '"inmet-v1"'
        return httpx.Response(304)

    first, second = fetch_twice_with_handler(InmetWarningProvider, handler, "SAM-AMZ")

    assert first.not_modified is False
    assert second.not_modified is True
    assert second.records == ()
    assert second.health.value == "OK"


def test_inmet_rejects_unsupported_region() -> None:
    with pytest.raises(ValueError, match="does not cover"):
        fetch_with_handler(
            InmetWarningProvider,
            lambda _request: json_response([]),
            "SEA-ISL",
        )


# -- SMN Mexico --------------------------------------------------------------


def _smn_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("cap.php"):
        return text_response(
            fixture_payload("smn_mx_feed.json"),
            content_type="application/atom+xml",
        )
    if path.endswith("avisossmn-lluvias-20261206-000000_cap.xml"):
        return text_response(
            fixture_payload("smn_mx_cap.json"),
            content_type="application/cap+xml",
        )
    if path.endswith("avisossmn-viento-20261206-010000_cap.xml"):
        return text_response(
            fixture_payload("smn_mx_cap_no_expiry.json"),
            content_type="application/cap+xml",
        )
    return httpx.Response(404)


def test_smn_follows_cap_documents_and_falls_back() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _smn_handler(request)

    batch = fetch_with_handler(SmnMexicoWarningProvider, handler, "LAT-GULF")

    assert len(requests) == 3
    assert batch.requests_made == 3
    assert len(batch.records) == 3
    assert batch.health.value == "PARTIAL"
    identifiers = {record.source_record_id for record in batch.records}
    assert "avisossmn-lluvias-SYNTH-001" in identifiers
    assert "avisossmn-viento-SYNTH-002" in identifiers
    no_expiry = next(record for record in batch.records if record.source_record_id.endswith("002"))
    assert no_expiry.valid_to is None
    assert no_expiry.area_geojson is None
    fallback = next(
        record for record in batch.records if record.source_record_id.endswith("cap.xml")
    )
    assert fallback.area_geojson is None
    assert fallback.alert_type == "Weather advisory"


def test_smn_cap_fetch_failure_keeps_feed_entry() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("cap.php"):
            return text_response(
                fixture_payload("smn_mx_feed.json"),
                content_type="application/atom+xml",
            )
        return httpx.Response(500)

    batch = fetch_with_handler(
        SmnMexicoWarningProvider,
        handler,
        "LAT-GULF",
        max_attempts=1,
    )

    assert len(batch.records) == 3
    assert batch.health.value == "PARTIAL"
    assert any(error.code == "http_5xx" for error in batch.errors)
    assert sum(1 for record in batch.records if record.cap_url) == 2


def test_smn_invalid_feed_is_failed() -> None:
    batch = fetch_with_handler(
        SmnMexicoWarningProvider,
        lambda _request: text_response("<not xml", content_type="application/atom+xml"),
        "LAT-GULF",
    )

    assert batch.records == ()
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "invalid_xml"


def test_smn_conditional_feed_get() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return text_response(
                fixture_payload("smn_mx_feed.json"),
                content_type="application/atom+xml",
                headers={"etag": '"smn-v1"'},
            )
        if request.headers.get("if-none-match") == '"smn-v1"':
            return httpx.Response(304)
        return _smn_handler(request)

    first, second = fetch_twice_with_handler(SmnMexicoWarningProvider, handler, "LAT-GULF")

    assert first.not_modified is False
    assert second.not_modified is True
    assert second.records == ()


# -- China CMA ---------------------------------------------------------------


def test_cma_aggregates_county_items_and_preserves_chinese() -> None:
    batch = fetch_with_handler(
        CmaWmoWarningProvider,
        lambda _request: text_response(
            fixture_payload("cma_wmo_rss.json"),
            content_type="application/rss+xml",
        ),
        "CHN-YUN",
    )

    assert len(batch.records) == 2
    assert batch.health.value == "PARTIAL"
    assert batch.attribution.startswith("CMA")
    first = next(record for record in batch.records if record.source_record_id == "SYNTH-CN-001")
    assert first.language == "zh-CN"
    assert first.headline.startswith("灵丘县")
    assert first.severity == "Moderate"
    assert first.is_overlay is False
    assert first.cap_url is not None


def test_cma_record_cap_is_reported() -> None:
    batch = fetch_with_handler(
        CmaWmoWarningProvider,
        lambda _request: text_response(fixture_payload("cma_wmo_rss.json")),
        "CHN-YUN",
        max_records=1,
    )

    assert len(batch.records) == 1
    assert any(error.code == "record_cap" for error in batch.errors)
    assert batch.health.value == "PARTIAL"


# -- India NDMA SACHET -------------------------------------------------------


def test_ndma_html_index_maps_cap_links() -> None:
    batch = fetch_with_handler(
        NdmaSachetWarningProvider,
        lambda _request: text_response(
            fixture_payload("ndma_sachet_index.json"),
            content_type="text/html",
        ),
        "IND-WGH",
    )

    assert len(batch.records) == 2
    assert batch.health.value == "PARTIAL"
    first = next(
        record for record in batch.records if record.source_record_id == "9000000000000001"
    )
    assert first.cap_url is not None
    assert "identifier=9000000000000001" in first.cap_url
    assert first.language == "en-IN"
    assert first.area_geojson is None
    assert first.valid_from == FETCHED_AT.replace(day=6, hour=9, minute=37, second=39)
    assert any(error.code == "missing_identifier" for error in batch.errors)
    assert any(error.code == "cap_detail_unavailable" for error in batch.errors)


def test_ndma_rss_variant_uses_xml_fields() -> None:
    batch = fetch_with_handler(
        NdmaSachetWarningProvider,
        lambda _request: text_response(
            fixture_payload("ndma_sachet_rss.json"),
            content_type="text/xml",
        ),
        "IND-WGH",
    )

    assert len(batch.records) == 1
    record = batch.records[0]
    assert record.source_record_id == "9000000000000003"
    assert record.alert_type == "Cyclone"
    assert record.severity == "Severe"
    assert record.area_description == "Odisha coast"


def test_ndma_unrecognized_payload_is_failed() -> None:
    batch = fetch_with_handler(
        NdmaSachetWarningProvider,
        lambda _request: text_response("<html><body>no links</body></html>"),
        "IND-WGH",
    )

    assert batch.records == ()
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "unrecognized_payload"


# -- Malaysia MET ------------------------------------------------------------


def test_malaysia_maps_validity_and_skips_no_advisory() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return json_response(_json_payload("malaysia_met.json"))

    batch = fetch_with_handler(MalaysiaMetWarningProvider, handler, "SEA-ISL")

    assert len(seen) == 1
    assert seen[0].url.path == "/weather/warning/"
    assert len(batch.records) == 2
    assert batch.health.value == "PARTIAL"
    first = batch.records[0]
    assert first.language == "ms-MY"
    assert first.headline.startswith("Amaran Angin Kencang")
    assert first.source_record_id.startswith("my-")
    assert first.valid_from.isoformat() == "2026-12-06T10:00:00+00:00"
    assert first.valid_to.isoformat() == "2026-12-06T14:00:00+00:00"
    second = batch.records[1]
    assert second.valid_to is None


def test_malaysia_rate_limit_uses_injected_clock() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(
        max_calls=4,
        period_seconds=60,
        clock=clock,
        sleep=clock.sleep,
    )
    requests = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        requests["count"] += 1
        return json_response([])

    async def _run() -> list[object]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            adapter = MalaysiaMetWarningProvider(
                client=client,
                clock=clock,
                sleep=clock.sleep,
                backoff_base=0.0,
                rate_limiter=limiter,
            )
            return [await adapter.fetch("SEA-ISL") for _ in range(5)]

    batches = asyncio.run(_run())

    assert requests["count"] == 5
    assert clock.sleeps == [60.0]
    assert all(batch.health.value == "OK" for batch in batches)
    assert clock.current.isoformat() == "2026-12-06T00:06:00+00:00"


def test_malaysia_invalid_json_is_failed() -> None:
    batch = fetch_with_handler(
        MalaysiaMetWarningProvider,
        lambda _request: text_response("{not json"),
        "SEA-ISL",
    )

    assert batch.records == ()
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "invalid_json"


# -- GDACS -------------------------------------------------------------------


def test_gdacs_maps_polygon_bbox_and_overlay_label() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return json_response(_json_payload("gdacs_events.json"))

    batch = fetch_with_handler(GdacsWarningProvider, handler, "SEA-ISL")

    assert len(seen) == 1
    assert seen[0].url.params["pagesize"] == "100"
    assert seen[0].url.params["eventlist"] == "EQ,TC,FL,VO,DR,WF"
    assert len(batch.records) == 3
    # Every feature now carries usable geometry (a Point is valid), so the
    # adapter is not PARTIAL (ADR-0018 §4.1). Before the point fix the flood
    # and quake geometry were dropped and the batch was PARTIAL.
    assert batch.health.value == "OK"
    assert "Disaster overlay" in batch.attribution
    tc = next(record for record in batch.records if record.source_record_id.startswith("TC-"))
    assert tc.alert_type == "Tropical cyclone"
    assert tc.severity == "Severe"
    assert tc.is_overlay is True
    assert tc.category.value == "DISASTER_OVERLAY"
    assert tc.area_geojson is not None
    flood = next(record for record in batch.records if record.source_record_id.startswith("FL-"))
    # The provider point is preserved exactly; a degenerate bbox is not an area.
    assert flood.area_geojson == {"type": "Point", "coordinates": [-70.0, 5.0]}
    assert flood.status is AlertStatus.EXPIRED
    quake = next(record for record in batch.records if record.source_record_id.startswith("EQ-"))
    # EQ-900003 has a non-degenerate bbox but a Point; the bbox is NOT promoted.
    assert quake.area_geojson == {"type": "Point", "coordinates": [0.5, 0.5]}
    assert quake.severity == "Minor"


def test_gdacs_pagination_stops_on_repeated_page() -> None:
    payload = _json_payload("gdacs_events.json")
    assert isinstance(payload, dict)
    features = payload["features"][:2]
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return json_response({"type": "FeatureCollection", "features": features})

    batch = fetch_with_handler(
        GdacsWarningProvider,
        handler,
        "SEA-ISL",
        page_size=2,
    )

    assert calls["count"] == 2
    assert len(batch.records) == 2


def test_gdacs_invalid_json_is_failed() -> None:
    batch = fetch_with_handler(
        GdacsWarningProvider,
        lambda _request: text_response("{not json"),
        "SEA-ISL",
    )

    assert batch.records == ()
    assert batch.health.value == "FAILED"
    assert batch.errors[0].code == "invalid_json"


def test_gdacs_page_size_validation() -> None:
    with pytest.raises(ValueError, match="page_size"):
        GdacsWarningProvider(page_size=101)
    with pytest.raises(ValueError, match="eventlist"):
        GdacsWarningProvider(eventlist=" ")
