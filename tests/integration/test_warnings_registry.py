"""Adapter registry completeness, overlay metadata and coverage consistency."""

from __future__ import annotations

import pytest

from app.integrations.warnings import (
    ALL_REGION_CODES,
    DEFAULT_REGISTRY,
    GdacsWarningProvider,
    InmetWarningProvider,
    WarningProvider,
    WarningRegistry,
    build_default_registry,
    coverage_for,
    get_provider,
    provider_ids,
)


def test_default_registry_contains_the_six_p0_adapters() -> None:
    assert provider_ids() == (
        "inmet",
        "smn_mx",
        "cma_wmo",
        "ndma_sachet",
        "malaysia_met",
        "gdacs",
    )
    assert len(DEFAULT_REGISTRY) == 6


def test_for_region_includes_national_and_overlay_providers() -> None:
    assert "inmet" in DEFAULT_REGISTRY.for_region("SAM-AMZ")
    assert "smn_mx" in DEFAULT_REGISTRY.for_region("LAT-GULF")
    assert "malaysia_met" in DEFAULT_REGISTRY.for_region("SEA-ISL")
    assert "gdacs" in DEFAULT_REGISTRY.for_region("SEA-ISL")
    assert "inmet" not in DEFAULT_REGISTRY.for_region("SEA-ISL")


def test_gdacs_registration_is_marked_overlay() -> None:
    registration = DEFAULT_REGISTRY.registration("gdacs")
    assert registration.is_overlay is True
    assert registration.factory is GdacsWarningProvider
    assert DEFAULT_REGISTRY.overlay_ids() == ("gdacs",)


def test_get_instantiates_a_provider() -> None:
    provider = get_provider("inmet")
    assert isinstance(provider, InmetWarningProvider)
    assert isinstance(provider, WarningProvider)


def test_unknown_provider_and_duplicate_registration() -> None:
    with pytest.raises(KeyError, match="unknown warning provider"):
        DEFAULT_REGISTRY.get("does_not_exist")

    registry = WarningRegistry()
    registry.register(
        "inmet",
        InmetWarningProvider,
        regions=("SAM-AMZ",),
    )
    with pytest.raises(ValueError, match="already registered"):
        registry.register(
            "inmet",
            InmetWarningProvider,
            regions=("SAM-AMZ",),
        )
    registry.register(
        "inmet",
        InmetWarningProvider,
        regions=("SAM-AMZ",),
        replace=True,
    )
    assert registry.ids() == ("inmet",)


def test_build_default_registry_is_independent() -> None:
    first = build_default_registry()
    second = build_default_registry()
    assert first.ids() == second.ids()
    first.register("test", InmetWarningProvider, regions=("SAM-AMZ",))
    assert "test" not in second


def test_every_coverage_provider_is_registered() -> None:
    for code in ALL_REGION_CODES:
        coverage = coverage_for(code)
        for provider_id in coverage.providers:
            assert provider_id in DEFAULT_REGISTRY
        for provider_id in coverage.overlay_providers:
            assert provider_id in DEFAULT_REGISTRY
            assert DEFAULT_REGISTRY.registration(provider_id).is_overlay is True
