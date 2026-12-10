"""Canonical warning types, provenance validation and health semantics."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.integrations.warnings import (
    AlertStatus,
    FeedHealth,
    InmetWarningProvider,
    Mode,
    WarningBatch,
    WarningCategory,
    WarningError,
    WarningProvider,
    WarningRecord,
    coerce_mode,
)

FETCHED_AT = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)
VALID_FROM = datetime(2026, 12, 6, 3, 1, tzinfo=UTC)
VALID_TO = datetime(2026, 12, 7, 2, 59, tzinfo=UTC)


def make_record(**overrides: object) -> WarningRecord:
    values = {
        "provider": "inmet",
        "source_record_id": "urn:oid:2.49.0.0.76.0.2026.90001.1",
        "alert_type": "Tempestade",
        "severity": "Moderate",
        "urgency": None,
        "certainty": None,
        "headline": "Tempestade",
        "description": "Synthetic description",
        "area_geojson": None,
        "valid_from": VALID_FROM,
        "valid_to": VALID_TO,
        "status": AlertStatus.ACTIVE,
        "cap_url": None,
        "language": "pt-BR",
        "fetched_at": FETCHED_AT,
    }
    values.update(overrides)
    return WarningRecord(**values)  # type: ignore[arg-type]


def test_mode_coercion_and_unknown_mode() -> None:
    assert coerce_mode("LIVE") is Mode.LIVE
    assert coerce_mode(Mode.REPLAY) is Mode.REPLAY
    with pytest.raises(ValueError, match="mode"):
        coerce_mode("SANDBOX")


def test_record_normalizes_string_status_and_mode() -> None:
    record = make_record(status="UPDATED", mode="REPLAY")
    assert record.status is AlertStatus.UPDATED
    assert record.mode is Mode.REPLAY


def test_record_requires_utc_and_valid_ordering() -> None:
    with pytest.raises(ValueError, match="valid_from"):
        make_record(valid_from=datetime(2026, 12, 6, 0, 0))
    with pytest.raises(ValueError, match="valid_to must be after"):
        make_record(valid_to=VALID_FROM)


def test_record_requires_non_empty_provider_and_identifier() -> None:
    with pytest.raises(ValueError, match="provider"):
        make_record(provider=" ")
    with pytest.raises(ValueError, match="source_record_id"):
        make_record(source_record_id="")


def test_record_dedup_key_and_missing_geometry_flags() -> None:
    record = make_record()
    assert record.dedup_key == ("inmet:urn:oid:2.49.0.0.76.0.2026.90001.1")
    assert record.has_geometry is False
    assert record.expiry_known is True
    assert record.official is True
    assert record.is_overlay is False


def test_overlay_category_and_missing_expiry() -> None:
    record = make_record(
        provider="gdacs",
        category=WarningCategory.DISASTER_OVERLAY,
        valid_to=None,
    )
    assert record.is_overlay is True
    assert record.official is False
    assert record.expiry_known is False
    assert record.is_expired() is False


def test_expiry_is_relative_to_fetched_at() -> None:
    record = make_record(
        valid_from=datetime(2026, 12, 6, 0, 0, tzinfo=UTC),
        valid_to=datetime(2026, 12, 6, 0, 1, tzinfo=UTC),
    )
    assert record.is_expired() is True
    assert record.is_expired(datetime(2026, 12, 5, 0, 0, tzinfo=UTC)) is False


def test_batch_health_is_explicit() -> None:
    error = WarningError(code="invalid_polygon", message="synthetic")
    partial = WarningBatch(
        records=(make_record(),),
        partial=True,
        errors=(error,),
        fetched_at=FETCHED_AT,
        source="inmet",
        health=FeedHealth.PARTIAL,
    )
    assert partial.health is FeedHealth.PARTIAL
    assert partial.record_count == 1
    assert partial.has_missing_geometry is True

    unknown = WarningBatch(
        records=(),
        partial=False,
        errors=(),
        fetched_at=FETCHED_AT,
        source="senamhi_peru",
        health=FeedHealth.UNKNOWN,
    )
    assert unknown.health is FeedHealth.UNKNOWN
    assert unknown.record_count == 0


def test_batch_rejects_naive_fetched_at() -> None:
    with pytest.raises(ValueError, match="fetched_at"):
        WarningBatch(
            records=(),
            partial=False,
            errors=(),
            fetched_at=datetime(2026, 12, 6, 0, 0),
            source="inmet",
            health=FeedHealth.OK,
        )


def test_adapter_satisfies_warning_provider_protocol() -> None:
    provider = InmetWarningProvider()
    assert isinstance(provider, WarningProvider)
    assert provider.PROVIDER_ID == "inmet"
