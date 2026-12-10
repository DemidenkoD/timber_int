"""Adapter registry for the warning sources (provider-agnostic dispatch)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .cma_wmo import CmaWmoWarningProvider
from .gdacs import GdacsWarningProvider
from .inmet import InmetWarningProvider
from .malaysia_met import MalaysiaMetWarningProvider
from .ndma_sachet import NdmaSachetWarningProvider
from .smn_mx import SmnMexicoWarningProvider
from .types import WarningProvider

ProviderFactory = Callable[..., WarningProvider]


@dataclass(frozen=True)
class ProviderRegistration:
    """Metadata for one registered warning adapter."""

    provider_id: str
    factory: ProviderFactory
    regions: tuple[str, ...]
    attribution: str
    is_overlay: bool = False


class WarningRegistry:
    """Mutable registry; ``build_default_registry`` wires the six P0 adapters."""

    def __init__(self) -> None:
        self._items: dict[str, ProviderRegistration] = {}

    def register(
        self,
        provider_id: str,
        factory: ProviderFactory,
        *,
        regions: tuple[str, ...],
        attribution: str = "",
        is_overlay: bool = False,
        replace: bool = False,
    ) -> ProviderRegistration:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        if not callable(factory):
            raise TypeError("factory must be callable")
        if not isinstance(regions, tuple) or not regions:
            raise ValueError("regions must be a non-empty tuple")
        if provider_id in self._items and not replace:
            raise ValueError(f"warning provider already registered: {provider_id!r}")
        registration = ProviderRegistration(
            provider_id=provider_id,
            factory=factory,
            regions=regions,
            attribution=attribution,
            is_overlay=is_overlay,
        )
        self._items[provider_id] = registration
        return registration

    def registration(self, provider_id: str) -> ProviderRegistration:
        try:
            return self._items[provider_id]
        except KeyError as exc:
            raise KeyError(f"unknown warning provider: {provider_id!r}") from exc

    def get(self, provider_id: str, **kwargs: object) -> WarningProvider:
        """Instantiate a registered adapter (kwargs go to its constructor)."""

        registration = self.registration(provider_id)
        return registration.factory(**kwargs)

    def ids(self) -> tuple[str, ...]:
        return tuple(self._items)

    def overlay_ids(self) -> tuple[str, ...]:
        return tuple(
            provider_id
            for provider_id, registration in self._items.items()
            if registration.is_overlay
        )

    def for_region(self, region_code: str) -> tuple[str, ...]:
        if not isinstance(region_code, str) or not region_code.strip():
            raise ValueError("region_code must be a non-empty string")
        return tuple(
            provider_id
            for provider_id, registration in self._items.items()
            if region_code in registration.regions
        )

    def __contains__(self, provider_id: object) -> bool:
        return provider_id in self._items

    def __len__(self) -> int:
        return len(self._items)


def build_default_registry() -> WarningRegistry:
    """Register the six P0 adapters confirmed by owner decision D-18."""

    registry = WarningRegistry()
    for factory in (
        InmetWarningProvider,
        SmnMexicoWarningProvider,
        CmaWmoWarningProvider,
        NdmaSachetWarningProvider,
        MalaysiaMetWarningProvider,
        GdacsWarningProvider,
    ):
        registry.register(
            factory.PROVIDER_ID,
            factory,
            regions=factory.REGIONS,
            attribution=factory.ATTRIBUTION,
            is_overlay=factory.IS_OVERLAY,
        )
    return registry


DEFAULT_REGISTRY = build_default_registry()


def get_provider(provider_id: str, **kwargs: object) -> WarningProvider:
    """Instantiate a provider from the default registry."""

    return DEFAULT_REGISTRY.get(provider_id, **kwargs)


def provider_ids() -> tuple[str, ...]:
    return DEFAULT_REGISTRY.ids()


__all__ = [
    "DEFAULT_REGISTRY",
    "ProviderFactory",
    "ProviderRegistration",
    "WarningRegistry",
    "build_default_registry",
    "get_provider",
    "provider_ids",
]
