"""Official-warning business key and in-batch dedup (``specs/03`` §7, BR-07).

Ported from the consolidated T1-08 suite: pure helpers, no database or network.
``business_key`` is ``provider:source_record_id`` and stays unique per provider
and mode, so a provider revision reuses the same alert row (AC-03).
"""

from __future__ import annotations

from datetime import timedelta

from warnings_test_support import FETCHED_AT, fixture_record

from app.integrations.warnings.types import Mode
from app.warnings import business_key, dedupe_warning_records


def test_business_key_keeps_short_identity() -> None:
    assert business_key("inmet", "SYNTH-001") == "inmet:SYNTH-001"


def test_business_key_hashes_overlong_identity_deterministically() -> None:
    source_id = "CAP-" + "x" * 300

    first = business_key("inmet", source_id)
    second = business_key("inmet", source_id)

    assert first == second
    assert len(first) <= 128
    assert first.startswith("sha256:")


def test_duplicates_collapse_to_latest_fetch_and_keep_first_order() -> None:
    now = FETCHED_AT
    older = fixture_record("created", source_record_id="SYNTH-1", fetched_at=now)
    newer = fixture_record(
        "created",
        source_record_id="SYNTH-1",
        headline="Newer",
        fetched_at=now + timedelta(minutes=1),
    )
    other = fixture_record("created", source_record_id="SYNTH-2", fetched_at=now)

    result = dedupe_warning_records([older, other, newer])

    assert [record.source_record_id for record in result] == ["SYNTH-1", "SYNTH-2"]
    assert result[0].headline == "Newer"
    assert result[0].fetched_at == now + timedelta(minutes=1)


def test_same_source_id_different_provider_is_not_deduped() -> None:
    now = FETCHED_AT
    first = fixture_record("created", provider="inmet", fetched_at=now)
    second = fixture_record(
        "created",
        provider="smn_mx",
        source_record_id="SYNTH-INMET-001",
        fetched_at=now,
    )

    result = dedupe_warning_records([first, second])

    assert len(result) == 2
    assert {record.provider for record in result} == {"inmet", "smn_mx"}


def test_terminal_status_wins_ties_at_same_instant() -> None:
    now = FETCHED_AT
    active = fixture_record(
        "created", source_record_id="SYNTH-TIE", status="ACTIVE", fetched_at=now
    )
    cancelled = fixture_record("cancelled", source_record_id="SYNTH-TIE", fetched_at=now)

    result = dedupe_warning_records([active, cancelled])

    assert len(result) == 1
    assert result[0].status.value == "CANCELLED"
    assert result[0].mode is Mode.LIVE
