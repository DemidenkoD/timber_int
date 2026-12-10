"""Hardened CAP/Atom/RSS parsing and geometry conversion."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from warnings_helpers import FETCHED_AT, fixture_payload

from app.integrations.warnings import (
    AlertStatus,
    CapParseError,
    Mode,
    parse_aware_datetime,
    parse_cap_alert,
    parse_cap_circle,
    parse_cap_polygon,
    parse_feed,
    parse_feed_entries,
)


def test_rss_feed_maps_cap_fields_and_language() -> None:
    result = parse_feed(
        fixture_payload("cma_wmo_rss.json"),
        provider="cma_wmo",
        fetched_at=FETCHED_AT,
        mode=Mode.LIVE,
        provider_attribution="synthetic",
    )

    assert len(result.records) == 3
    assert result.errors == ()
    first = result.records[0]
    assert first.source_record_id == "SYNTH-CN-001"
    assert first.alert_type == "Dense fog"
    assert first.severity == "Moderate"
    assert first.area_description == "灵丘县"
    assert first.language == "zh-CN"
    assert first.headline == "灵丘县气象台发布大雾黄色预警"
    assert first.cap_url is not None
    assert first.valid_to is None
    assert first.status is AlertStatus.ACTIVE


def test_atom_entries_are_exposed_before_normalization() -> None:
    feed = parse_feed_entries(fixture_payload("smn_mx_feed.json"))

    assert len(feed.entries) == 3
    assert feed.entries[0].identifier is not None
    assert feed.entries[0].link is not None
    assert feed.entries[0].title == "Frente frío sintético"
    assert feed.entries[2].link is None


def test_cap_alert_maps_polygon_validity_and_provenance() -> None:
    result = parse_cap_alert(
        fixture_payload("smn_mx_cap.json"),
        provider="smn_mx",
        fetched_at=FETCHED_AT,
        source_url="https://smn.conagua.gob.mx/tools/PHP/feedsmn/FILES/xml_cap/a_cap.xml",
        provider_attribution="synthetic",
    )

    assert result.errors == ()
    record = result.records[0]
    assert record.source_record_id == "avisossmn-lluvias-SYNTH-001"
    assert record.severity == "Moderate"
    assert record.urgency == "Future"
    assert record.certainty == "Possible"
    assert record.area_geojson == {
        "type": "Polygon",
        "coordinates": [
            [
                [-96.0, 20.0],
                [-96.0, 21.0],
                [-95.0, 21.0],
                [-95.0, 20.0],
                [-96.0, 20.0],
            ]
        ],
    }
    assert record.valid_from == datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    assert record.valid_to == datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    assert record.status is AlertStatus.ACTIVE
    assert record.language == "es-MX"
    assert record.cap_url is not None


def test_cap_alert_without_expires_keeps_unknown_expiry() -> None:
    result = parse_cap_alert(
        fixture_payload("smn_mx_cap_no_expiry.json"),
        provider="smn_mx",
        fetched_at=FETCHED_AT,
    )

    record = result.records[0]
    assert record.valid_to is None
    assert record.status is AlertStatus.UPDATED
    assert record.area_geojson is None


def test_malformed_item_does_not_abort_the_batch() -> None:
    result = parse_feed(
        fixture_payload("malformed_partial.json"),
        provider="synthetic",
        fetched_at=FETCHED_AT,
    )

    assert len(result.records) == 1
    assert result.records[0].source_record_id == "SYNTH-GOOD"
    codes = {error.code for error in result.errors}
    assert "missing_identifier" in codes


def test_parse_feed_entries_rejects_cap_alert() -> None:
    with pytest.raises(CapParseError) as exc_info:
        parse_feed_entries(fixture_payload("smn_mx_cap.json"))
    assert exc_info.value.code == "not_a_feed"


def test_polygon_parsing_valid_and_invalid() -> None:
    geometry = parse_cap_polygon("20.0,-96.0 20.0,-95.0 21.0,-95.0")
    assert geometry is not None
    assert geometry["type"] == "Polygon"
    assert geometry["coordinates"][0][0] == geometry["coordinates"][0][-1]

    with pytest.raises(CapParseError) as exc_info:
        parse_cap_polygon("not-a-coordinate")
    assert exc_info.value.code == "invalid_polygon"

    with pytest.raises(CapParseError):
        parse_cap_polygon("91.0,0.0 92.0,0.0 93.0,0.0")


def test_circle_becomes_closed_geodesic_polygon() -> None:
    geometry = parse_cap_circle("1.5,110.3 50")

    assert geometry is not None
    ring = geometry["coordinates"][0]
    assert len(ring) == 33
    assert ring[0] == ring[-1]
    assert all(109.0 < point[0] < 112.0 for point in ring)
    assert all(0.0 < point[1] < 2.5 for point in ring)


def test_circle_rejects_bad_input() -> None:
    with pytest.raises(CapParseError):
        parse_cap_circle("1.5,110.3")
    with pytest.raises(CapParseError):
        parse_cap_circle("1.5,110.3 -5")


def test_aware_datetime_parses_iso_and_rfc() -> None:
    assert parse_aware_datetime("2026-12-06T00:00:00Z") == datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
    assert parse_aware_datetime("Sun, 06 Dec 2026 09:37:39 GMT") == datetime(
        2026, 12, 6, 9, 37, 39, tzinfo=UTC
    )
    assert parse_aware_datetime("not-a-date") is None
    assert parse_aware_datetime(None) is None


def test_doctype_and_entity_declarations_are_rejected() -> None:
    doctype = '<?xml version="1.0"?><!DOCTYPE alert SYSTEM "x"><alert/>'
    with pytest.raises(CapParseError) as exc_info:
        parse_cap_alert(doctype, provider="x", fetched_at=FETCHED_AT)
    assert exc_info.value.code == "unsafe_xml"

    entity = '<?xml version="1.0"?><!ENTITY x "y"><alert/>'
    with pytest.raises(CapParseError) as exc_info:
        parse_cap_alert(entity, provider="x", fetched_at=FETCHED_AT)
    assert exc_info.value.code == "unsafe_xml"


def test_size_and_depth_caps_are_enforced() -> None:
    with pytest.raises(CapParseError) as exc_info:
        parse_cap_alert("x" * 100, provider="x", fetched_at=FETCHED_AT, max_bytes=10)
    assert exc_info.value.code == "response_too_large"

    nested = "<alert>" + "<a>" * 10 + "</a>" * 10 + "</alert>"
    with pytest.raises(CapParseError) as exc_info:
        parse_cap_alert(nested, provider="x", fetched_at=FETCHED_AT, max_depth=3)
    assert exc_info.value.code == "xml_too_deep"


def test_cap_alert_requires_identifier() -> None:
    result = parse_cap_alert(
        '<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">'
        "<info><event>Flood</event></info></alert>",
        provider="x",
        fetched_at=FETCHED_AT,
    )

    assert result.records == ()
    assert result.errors[0].code == "missing_identifier"


def test_invalid_expires_is_reported_and_nulled() -> None:
    result = parse_cap_alert(
        '<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">'
        "<identifier>SYNTH-BAD-EXPIRES</identifier>"
        "<sent>2026-12-06T00:00:00Z</sent>"
        "<info><event>Flood</event><onset>2026-12-06T10:00:00Z</onset>"
        "<expires>2026-12-06T09:00:00Z</expires></info></alert>",
        provider="x",
        fetched_at=FETCHED_AT,
    )

    assert result.records[0].valid_to is None
    assert any(error.code == "invalid_expires" for error in result.errors)


def test_rss_cancellation_with_expires_before_publication_is_cancelled() -> None:
    """CMA/WMO cancellation items publish later than their effective instant.

    The item must be ``CANCELLED`` with a zero-length validity anchored at the
    cancellation instant, not ``ACTIVE`` with an invented UNKNOWN expiry.
    """

    payload = (
        "<rss version='2.0' xmlns:cap='urn:oasis:names:tc:emergency:cap:1.1'>"
        "<channel><language>en</language><item>"
        "<title>Ulan County Meteorological Observatory lifts the blue warning "
        "signal for blizzard [IV/general]</title>"
        "<description>Synthetic cancellation of a blizzard warning.</description>"
        "<link>https://example.invalid/cap/cancel.xml</link>"
        "<pubDate>Sun, 06 Dec 2026 10:07:12 +0000</pubDate>"
        "<guid isPermaLink='false'>SYNTH-CANCEL-001</guid>"
        "<cap:expires>Sun, 06 Dec 2026 09:35:00 +0000</cap:expires>"
        "<cap:event>Blizzard</cap:event>"
        "<cap:severity>Minor</cap:severity>"
        "<cap:areaDesc>Ulan County</cap:areaDesc>"
        "</item></channel></rss>"
    )

    result = parse_feed(
        payload,
        provider="cma_wmo",
        fetched_at=FETCHED_AT,
        mode=Mode.LIVE,
    )

    record = result.records[0]
    assert record.status is AlertStatus.CANCELLED
    # The inconsistent provider expiry is explicit, never invented.
    assert record.valid_to is None
    assert any(error.code == "invalid_expires" for error in result.errors)
