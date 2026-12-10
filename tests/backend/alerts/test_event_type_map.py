"""The event-type map fixture is data and encodes ``specs/07`` §5.6 exactly."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.integrations.warnings.event_type_map import (
    load_event_type_map,
    normalize_event_type,
    parse_event_type_map,
)

FIXTURE = (
    Path(__file__).resolve().parents[3] / "src" / "fixtures" / "warnings" / "event_type_map.json"
)


def _payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _match(alert_type: str):
    return load_event_type_map().match(alert_type)


# ---------------------------------------------------------------------------
# Fixture shape and provenance
# ---------------------------------------------------------------------------


def test_fixture_is_present_and_has_provenance():
    payload = _payload()

    assert payload["_fixture"]["synthetic"] is True
    assert "SYNTHETIC OFFICIAL-GRADE" in payload["_fixture"]["label"]
    assert "specs/07" in payload["_fixture"]["source"]
    assert payload["_fixture"]["version"] == 1
    assert payload["version"] == 1
    assert payload["match_order"] == "first"


def test_fixture_parses_into_eight_ranked_rows():
    event_map = load_event_type_map()

    assert [row.rank for row in event_map.rows] == list(range(1, 9))
    assert event_map.source.endswith("event_type_map.json")
    assert event_map.fallback_hazard == "UNKNOWN"
    assert event_map.fallback_tier == "ADVISORY"


def test_only_rows_one_to_six_are_impactful():
    event_map = load_event_type_map()

    assert event_map.impactful_ranks == (1, 2, 3, 4, 5, 6)
    for row in event_map.rows:
        assert row.impact_tier == ("IMPACTFUL" if row.rank <= 6 else "ADVISORY")


# ---------------------------------------------------------------------------
# Every §5.6 family
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alert_type", "hazard_class"),
    [
        ("Tropical Cyclone", "STORM"),
        ("Hurricane", "STORM"),
        ("Super Typhoon", "STORM"),
        ("Ciclone", "STORM"),
        ("Tifon", "STORM"),
        ("Severe Thunderstorm", "STORM"),
        ("Tempestade Tropical", "STORM"),
        ("Tempestad", "STORM"),
        ("Ribut Petir", "STORM"),
        ("Storm", "STORM"),
        ("Gale Warning", "WIND"),
        ("Strong Wind", "WIND"),
        ("Vendaval", "WIND"),
        ("Vento Forte", "WIND"),
        ("Viento Fuerte", "WIND"),
        ("Angin Kencang", "WIND"),
        ("Coastal Flood", "FLOOD"),
        ("Enchente", "FLOOD"),
        ("Inundacion", "FLOOD"),
        ("Banjir", "FLOOD"),
        ("Flash Flood", "FLOOD"),
        ("Intense Rain", "PRECIP"),
        ("Heavy Rain", "PRECIP"),
        ("Chuvas Intensas", "PRECIP"),
        ("Lluvias Fuertes", "PRECIP"),
        ("Hujan Lebat", "PRECIP"),
        ("Wildfire", "OTHER"),
        ("Forest Fire", "OTHER"),
        ("Incendio", "OTHER"),
    ],
)
def test_six_impactful_families(alert_type: str, hazard_class: str):
    hit = _match(alert_type)

    assert hit is not None
    assert hit.hazard_class == hazard_class
    assert hit.impact_tier == "IMPACTFUL"
    assert hit.rank <= 6


@pytest.mark.parametrize(
    ("alert_type", "hazard_class"),
    [
        ("Rain", "PRECIP"),
        ("Lluvia", "PRECIP"),
        ("Chuva", "PRECIP"),
        ("Hujan", "PRECIP"),
        ("Drizzle", "PRECIP"),
        ("Wind", "WIND"),
        ("Vento", "WIND"),
        ("Viento", "WIND"),
        ("Angin", "WIND"),
    ],
)
def test_advisory_rows_seven_and_eight(alert_type: str, hazard_class: str):
    hit = _match(alert_type)

    assert hit is not None
    assert hit.hazard_class == hazard_class
    assert hit.impact_tier == "ADVISORY"
    assert hit.rank in (7, 8)


def test_first_matching_row_wins():
    # "heavy rain" must beat row 7 "rain", not fall through as advisory.
    heavy = _match("Heavy Rain")
    assert (heavy.rank, heavy.impact_tier) == (5, "IMPACTFUL")

    strong = _match("Strong Wind")
    assert (strong.rank, strong.impact_tier) == (3, "IMPACTFUL")

    flash = _match("Flash Flood")
    assert (flash.rank, flash.impact_tier) == (4, "IMPACTFUL")


@pytest.mark.parametrize("alert_type", ["Sandstorm", "Dust Storm", "duststorm"])
def test_storm_row_excludes_sand_and_dust(alert_type: str):
    # ``storm`` matches row 2 but the exclude list keeps it unclassified.
    assert _match(alert_type) is None


def test_unmapped_event_type_has_no_hit():
    assert _match("Volcanic Eruption") is None
    assert _match("UNKNOWN") is None
    assert _match("") is None
    assert _match(None) is None


def test_matching_is_casefolded_and_accent_stripped():
    assert _match("TIFÓN").impact_tier == "IMPACTFUL"
    assert _match("inundación").hazard_class == "FLOOD"
    assert _match("  TEMPESTADE   tropical ").rank == 2


def test_normalise_collapses_whitespace_and_accents():
    assert normalize_event_type("  Tifón  ") == "tifon"
    assert normalize_event_type("Ribut\tPetir") == "ribut petir"
    assert normalize_event_type(None) == ""


# ---------------------------------------------------------------------------
# The loader refuses a drifted fixture rather than guessing
# ---------------------------------------------------------------------------


def test_parser_rejects_an_unnormalised_keyword():
    payload = _payload()
    payload["rows"][0]["keywords"] = ["Cyclone"]

    with pytest.raises(ValueError, match="casefolded"):
        parse_event_type_map(payload)


def test_parser_rejects_an_impactful_row_after_six():
    payload = _payload()
    payload["rows"][6]["impact_tier"] = "IMPACTFUL"

    with pytest.raises(ValueError, match="six"):
        parse_event_type_map(payload)


def test_parser_rejects_a_non_advisory_fallback():
    payload = _payload()
    payload["fallback"]["impact_tier"] = "IMPACTFUL"

    with pytest.raises(ValueError, match="fallback"):
        parse_event_type_map(payload)


def test_parser_requires_rows_out_of_the_six_families_as_advisory():
    payload = _payload()
    # Remove one IMPACTFUL family (row 1) so the six-family invariant fails.
    payload["rows"][0]["impact_tier"] = "ADVISORY"

    with pytest.raises(ValueError, match="rows 1-6"):
        parse_event_type_map(payload)
