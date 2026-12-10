"""Pure correlation rules for preliminary case creation (P1-10, BR-04, BR-07).

This module is deliberately free of I/O: no session, no clock, no network.  It
takes an already mode-scoped snapshot and returns a deterministic plan.  The
database layer (:mod:`app.correlation.service`) loads the snapshot, supplies an
explicit ``now`` and persists the plan; nothing here reads ``datetime.now()``.

Decision rule (``specs/04`` P1-10, ADR-0020 §3.6):

1. a relevant internal alert **or** official warning exists for the region;
2. the species is present in the case region **and** its global stockpile has
   ``to_acquire_m3 > 0`` (the DB layer loads only those species through T1-69's
   single derivation);
3. broad supply context exists and is not ``UNKNOWN`` where required.

A weather event without a matching species/gap stays visible in the alert feed
but produces no candidate here (BR-04).  The v0.2 per-order matcher is retired;
there is no demand dimension in the snapshot or the plan.

Stable business key (BR-07, ``specs/03`` §7, ADR-0020 §3.6): one case per
``sha256(region_id | trigger_key | mode)`` where ``trigger_key`` is
``internal:<rule_id>`` for a rule-engine alert and ``official:<alert_type>`` for
a provider warning. There is no species or demand segment: every matched
species becomes a line on the one case. All alerts in one group are attached to
the same case: the first becomes ``TRIGGER``, later internal alerts become
``RELATED`` and later official warnings ``OFFICIAL_CONTEXT``. Re-running the
same evaluation therefore re-uses the case, never duplicates it.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from app.models.enums import AlertRelationship, Mode, PresenceStatus
from app.models.weather import AlertKind

#: ``AlertKind`` values are compared by identity (StrEnum members are singles).
_INTERNAL = AlertKind.INTERNAL

_UNKNOWN_LABEL = "UNKNOWN"
_CASE_KEY_MAX = 128


@dataclass(frozen=True, slots=True)
class RegionSignal:
    """The mode-scoped region under evaluation."""

    region_id: uuid.UUID
    code: str
    name: str
    mode: Mode


@dataclass(frozen=True, slots=True)
class AlertSignal:
    """One relevant weather alert, independent of the ORM object."""

    alert_id: uuid.UUID
    alert_kind: AlertKind
    alert_type: str
    rule_id: str | None
    severity: str | None
    urgency: str | None
    headline: str
    fetched_at: datetime
    valid_from: datetime
    valid_to: datetime | None

    @property
    def trigger_group(self) -> str:
        """Deterministic group key used by the case business key (BR-07)."""

        if self.alert_kind is _INTERNAL:
            return f"internal:{self.rule_id}"
        return f"official:{self.alert_type.strip().upper() or _UNKNOWN_LABEL}"


@dataclass(frozen=True, slots=True)
class SpeciesSignal:
    """One species with a positive global stockpile gap."""

    species_id: uuid.UUID
    species_name: str


@dataclass(frozen=True, slots=True)
class SupplyContext:
    """Broad regional presence for one candidate species (``specs/03`` §2.1)."""

    species_id: uuid.UUID
    presence_status: PresenceStatus

    @property
    def is_usable(self) -> bool:
        """``UNKNOWN`` is an explicit data gap and blocks automatic creation."""

        return self.presence_status is not PresenceStatus.UNKNOWN


@dataclass(frozen=True, slots=True)
class CorrelationSnapshot:
    """Everything the pure rules need; every collection is already mode-scoped."""

    region: RegionSignal
    alerts: tuple[AlertSignal, ...]
    species: tuple[SpeciesSignal, ...]
    supply: Mapping[uuid.UUID, SupplyContext]


@dataclass(frozen=True, slots=True)
class CandidateCase:
    """One case the DB layer should create or extend."""

    dedup_key: str
    case_key: str
    title: str
    trigger_group: str
    species: SpeciesSignal
    presence_status: PresenceStatus
    alerts: tuple[AlertSignal, ...]

    @property
    def trigger(self) -> AlertSignal:
        return self.alerts[0]


@dataclass(frozen=True, slots=True)
class SkippedCorrelation:
    """Why one alert/species pair produced no candidate (kept for the caller)."""

    alert_id: uuid.UUID
    species_id: uuid.UUID
    reason: str


@dataclass(frozen=True, slots=True)
class CorrelationPlan:
    region: RegionSignal
    candidates: tuple[CandidateCase, ...]
    skipped: tuple[SkippedCorrelation, ...]


NO_SUPPLY_CONTEXT = "NO_SUPPLY_CONTEXT"
SUPPLY_UNKNOWN = "SUPPLY_UNKNOWN"


def _digest(*parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _slug(value: str) -> str:
    cleaned = "".join(char if char.isalnum() else "-" for char in value.strip()).strip("-")
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.upper() or _UNKNOWN_LABEL


def dedup_key_for(
    *,
    mode: Mode,
    region_id: uuid.UUID,
    trigger_key: str,
) -> str:
    """Stable case business key: ``sha256(region_id | trigger_key | mode)``.

    v0.3 (ADR-0020 §3.6, ``specs/03`` §7) drops the demand and species segments:
    the hazard and sampled location are already in ``trigger_key``, and every
    matched species is carried as a case line. A 64-character hex digest fits
    ``acquisition_opportunities.dedup_key`` (``varchar(128)``). ``mode`` is part
    of the key, so LIVE and REPLAY can never collapse into one case (C-04).
    """

    return _digest(region_id, trigger_key, mode.value)


def case_key_for(
    *,
    region_code: str,
    trigger_key: str,
    dedup_key: str,
) -> str:
    """Human-readable, deterministic ``case_key`` (unique per mode).

    v0.3 drops the demand hex segment (ADR-0020 §3.6). ``mode`` is not embedded
    because the uniqueness constraint is already ``(mode, case_key)``. The dedup
    digest suffix keeps two trigger keys that slug to the same label distinct.
    """

    group = _slug(trigger_key)[: _CASE_KEY_MAX - 60]
    return f"{region_code}-{group}-{dedup_key[:12]}"


def title_for(*, region: RegionSignal, species: SpeciesSignal, alert: AlertSignal) -> str:
    """Deterministic operator-facing title (no model-generated text)."""

    headline = alert.headline.strip() or alert.alert_type.strip() or _UNKNOWN_LABEL
    title = f"{region.name}: {species.species_name} — {headline}"
    return title[:255]


def relationship_for(alert: AlertSignal, *, first: bool) -> AlertRelationship:
    """``TRIGGER`` for the alert that opened the case, context afterwards."""

    if first:
        return AlertRelationship.TRIGGER
    if alert.alert_kind is _INTERNAL:
        return AlertRelationship.RELATED
    return AlertRelationship.OFFICIAL_CONTEXT


def _ordered_alerts(alerts: tuple[AlertSignal, ...]) -> list[AlertSignal]:
    return sorted(alerts, key=lambda alert: (alert.fetched_at, str(alert.alert_id)))


def _ordered_species(species: tuple[SpeciesSignal, ...]) -> list[SpeciesSignal]:
    return sorted(species, key=lambda item: (item.species_name.casefold(), str(item.species_id)))


def evaluate(snapshot: CorrelationSnapshot) -> CorrelationPlan:
    """Apply the three P1-10 conditions and return a deterministic plan.

    No candidate is produced when there is no alert or no species with a stock
    gap. Supply context that is absent or ``UNKNOWN`` skips the pair with an
    explicit reason (C-09: missing data is visible, not an all-clear). Several
    species in one trigger group produce several candidates that share one
    ``dedup_key``; the DB layer applies the first as a new case and adds the
    rest as species lines, so one hazard is one case.
    """

    ordered_species = _ordered_species(snapshot.species)
    groups: dict[str, list[AlertSignal]] = {}
    for alert in _ordered_alerts(snapshot.alerts):
        groups.setdefault(alert.trigger_group, []).append(alert)

    candidates: list[CandidateCase] = []
    skipped: list[SkippedCorrelation] = []
    for group in sorted(groups):
        group_alerts = tuple(groups[group])
        first_alert = group_alerts[0]
        for species in ordered_species:
            supply = snapshot.supply.get(species.species_id)
            if supply is None:
                skipped.append(
                    SkippedCorrelation(
                        alert_id=first_alert.alert_id,
                        species_id=species.species_id,
                        reason=NO_SUPPLY_CONTEXT,
                    )
                )
                continue
            if not supply.is_usable:
                skipped.append(
                    SkippedCorrelation(
                        alert_id=first_alert.alert_id,
                        species_id=species.species_id,
                        reason=SUPPLY_UNKNOWN,
                    )
                )
                continue
            dedup_key = dedup_key_for(
                mode=snapshot.region.mode,
                region_id=snapshot.region.region_id,
                trigger_key=group,
            )
            candidates.append(
                CandidateCase(
                    dedup_key=dedup_key,
                    case_key=case_key_for(
                        region_code=snapshot.region.code,
                        trigger_key=group,
                        dedup_key=dedup_key,
                    ),
                    title=title_for(
                        region=snapshot.region,
                        species=species,
                        alert=first_alert,
                    ),
                    trigger_group=group,
                    species=species,
                    presence_status=supply.presence_status,
                    alerts=group_alerts,
                )
            )

    return CorrelationPlan(
        region=snapshot.region,
        candidates=tuple(candidates),
        skipped=tuple(skipped),
    )


__all__ = [
    "NO_SUPPLY_CONTEXT",
    "SUPPLY_UNKNOWN",
    "AlertSignal",
    "CandidateCase",
    "CorrelationPlan",
    "CorrelationSnapshot",
    "RegionSignal",
    "SkippedCorrelation",
    "SpeciesSignal",
    "SupplyContext",
    "case_key_for",
    "dedup_key_for",
    "evaluate",
    "relationship_for",
    "title_for",
]
