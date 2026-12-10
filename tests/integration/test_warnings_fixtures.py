"""Fixture hygiene: synthetic or recorded provenance, size, labels and gap marker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

WARNING_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "src" / "fixtures" / "warnings"
REQUIRED_META = {
    "source",
    "mode",
    "fetched_at",
    "valid_from",
    "valid_to",
    "synthetic",
    "label",
    "notes",
    "attribution",
}


#: The event-type classification map lives beside the provider fixtures but is
#: not one: it is the normative D-61 vocabulary (``specs/07`` §5.6), a data table
#: with no provider payload, provenance timestamp or validity window. The
#: provider-fixture tests below therefore exclude it, and it carries its own
#: invariants (``test_event_type_map_is_a_versioned_first_match_table``) rather
#: than being exempted from scrutiny.
EVENT_TYPE_MAP = "event_type_map.json"


def _fixture_files() -> list[Path]:
    return [
        path for path in sorted(WARNING_FIXTURE_DIR.glob("*.json")) if path.name != EVENT_TYPE_MAP
    ]


def test_fixture_directory_contains_every_adapter_sample() -> None:
    names = {path.name for path in _fixture_files()}
    assert {
        "inmet_active.json",
        "smn_mx_feed.json",
        "cma_wmo_rss.json",
        "ndma_sachet_index.json",
        "malaysia_met.json",
        "gdacs_events.json",
        "malformed_partial.json",
        "gap_coverage.json",
    } <= names


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda path: path.name)
def test_every_fixture_has_synthetic_provenance(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "_fixture" in data
    meta = data["_fixture"]
    assert set(meta) >= REQUIRED_META
    assert meta["mode"] in {"LIVE", "REPLAY"}
    if meta["synthetic"] is True:
        assert "SYNTHETIC" in meta["label"]
        assert "Shape recorded from public API docs; values synthetic" in meta["notes"]
    else:
        # A recorded sample is real observed public-provider data: it may not
        # claim to be synthetic, and its provenance must say so explicitly.
        assert meta["synthetic"] is False
        assert "RECORDED" in meta["label"]
        assert "observed" in meta["notes"].casefold()
    assert meta["attribution"]


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda path: path.name)
def test_fixtures_are_small_and_carry_a_payload(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) < 65_536
    data = json.loads(text)
    if path.name == "gap_coverage.json":
        assert isinstance(data["gaps"], list) and data["gaps"]
    elif data["_fixture"]["synthetic"] is False:
        # A recorded sample carries the provider-shaped features themselves;
        # only synthetic fixtures wrap the provider body in a payload string.
        assert isinstance(data["events"], list) and data["events"]
    else:
        assert isinstance(data["payload"], str) and data["payload"].strip()


def test_event_type_map_is_a_versioned_first_match_table() -> None:
    """The D-61 map is data, so its shape is pinned like any other fixture."""

    data = json.loads((WARNING_FIXTURE_DIR / EVENT_TYPE_MAP).read_text("utf-8"))
    assert isinstance(data["version"], int) and data["version"] >= 1
    assert data["match_order"] == "first"

    rows = data["rows"]
    ranks = [row["rank"] for row in rows]
    assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks), "ranks are unique and ordered"
    for row in rows:
        assert row["keywords"], "every row matches at least one keyword"
        # The resolver casefolds and strips accents before matching, so a stored
        # keyword that is not already normalised would never match.
        assert row["keywords"] == [keyword.casefold() for keyword in row["keywords"]]
        assert row["hazard_class"] in {"WIND", "STORM", "FLOOD", "PRECIP", "OTHER"}
        assert row["impact_tier"] in {"IMPACTFUL", "ADVISORY"}

    impactful = [row["rank"] for row in rows if row["impact_tier"] == "IMPACTFUL"]
    assert impactful == [1, 2, 3, 4, 5, 6], (
        "only the storm/wind/flood/rain/fire rows may promote an official "
        "warning to IMPACTFUL; a generic rain or wind row is ADVISORY"
    )
    # An unmapped event type is UNKNOWN, never dropped and never guessed.
    assert data["fallback"] == {
        "hazard_class": "UNKNOWN",
        "impact_tier": "ADVISORY",
        "reason": "unmapped event type",
    }


def test_no_personal_or_secret_data_in_fixtures() -> None:
    for path in _fixture_files():
        lowered = path.read_text(encoding="utf-8").casefold()
        for marker in ("password", "api_key", "secret", "@example.com"):
            assert marker not in lowered


def test_gap_marker_lists_unknown_and_stale_gaps() -> None:
    data = json.loads((WARNING_FIXTURE_DIR / "gap_coverage.json").read_text("utf-8"))
    gaps = data["gaps"]
    assert {gap["region_code"] for gap in gaps} == {
        "SAM-AMZ",
        "LAT-GULF",
        "IND-WGH",
        "SEA-ISL",
    }
    assert any(gap["status"] == "STALE" for gap in gaps)
    assert sum(1 for gap in gaps if gap["status"] == "UNKNOWN") >= 4


def test_missing_expiry_fixture_declares_unknown_validity() -> None:
    data = json.loads((WARNING_FIXTURE_DIR / "smn_mx_cap_no_expiry.json").read_text("utf-8"))
    assert data["_fixture"]["valid_to"] is None
    assert "<expires>" not in data["payload"]
