"""Official-warning event-type classification map (``specs/07`` §5.6, D-61).

The map is **data**, not code: it lives in
``src/fixtures/warnings/event_type_map.json`` and a keyword/language change is a
new versioned fixture (``specs/07`` §5.6). This module is the integration-layer
reader: it normalises the incoming ``alert_type`` exactly as the spec says
(casefolded and accent-stripped), applies the fixed first-hit-wins order and
returns the mapped hazard class / impact tier.

The map classifies presentation only; it never sets severity, urgency,
certainty, priority, compliance or case state. Overlay forcing is applied by the
caller (``app.alerts.classification``), not here: the table itself has no
provider knowledge.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

#: Configuration vocabulary; ``UNKNOWN`` exists only in the presentation enum
#: and is the documented fallback for an unmapped event type.
CONFIGURED_HAZARD_CLASSES: frozenset[str] = frozenset({"WIND", "STORM", "FLOOD", "PRECIP", "OTHER"})
CONFIGURED_IMPACT_TIERS: frozenset[str] = frozenset({"IMPACTFUL", "ADVISORY"})

#: ``specs/07`` §5.6: only the six mapped families may be IMPACTFUL.
IMPACTFUL_RANK_LIMIT = 6

DEFAULT_FALLBACK_HAZARD = "UNKNOWN"
DEFAULT_FALLBACK_TIER = "ADVISORY"


def normalize_event_type(value: str | None) -> str:
    """Casefold and accent-strip an event type for deterministic matching.

    ``"Tempestade Tropical"`` and ``"TEMPESTADE  tropical"`` both become
    ``"tempestade tropical"``; ``"Tifón"`` becomes ``"tifon"``. A ``None`` or
    empty value normalises to ``""`` and matches nothing.
    """

    if value is None:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


@dataclass(frozen=True, slots=True)
class EventTypeRow:
    """One map row; ``keywords`` are already normalised in the fixture."""

    rank: int
    keywords: tuple[str, ...]
    hazard_class: str
    impact_tier: str
    excludes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EventTypeMatch:
    """A resolved map hit: the row, the matched keyword and the mapped values."""

    rank: int
    keyword: str
    hazard_class: str
    impact_tier: str


@dataclass(frozen=True, slots=True)
class EventTypeMap:
    """The parsed, validated map."""

    version: int
    source: str
    rows: tuple[EventTypeRow, ...]
    fallback_hazard: str = DEFAULT_FALLBACK_HAZARD
    fallback_tier: str = DEFAULT_FALLBACK_TIER

    def match(self, alert_type: str | None) -> EventTypeMatch | None:
        normalized = normalize_event_type(alert_type)
        if not normalized:
            return None
        for row in self.rows:
            if any(exclude in normalized for exclude in row.excludes):
                continue
            for keyword in row.keywords:
                if keyword in normalized:
                    return EventTypeMatch(
                        rank=row.rank,
                        keyword=keyword,
                        hazard_class=row.hazard_class,
                        impact_tier=row.impact_tier,
                    )
        return None

    @property
    def impactful_ranks(self) -> tuple[int, ...]:
        return tuple(row.rank for row in self.rows if row.impact_tier == "IMPACTFUL")


def default_event_type_map_path() -> Path:
    """Return the checked-in fixture path independent of the process cwd."""

    return Path(__file__).resolve().parents[4] / "fixtures" / "warnings" / "event_type_map.json"


def _require_text(value: Any, *, field: str) -> str:
    text = str(value).strip() if value is not None else ""
    if not text:
        raise ValueError(f"event_type_map: {field} must be a non-empty string")
    return text


def _require_normalized(value: Any, *, field: str) -> str:
    text = _require_text(value, field=field)
    normalized = normalize_event_type(text)
    if normalized != text:
        raise ValueError(
            f"event_type_map: {field} {text!r} must already be casefolded and "
            f"accent-stripped ({normalized!r})"
        )
    return normalized


def parse_event_type_map(payload: dict[str, Any], *, source: str = "") -> EventTypeMap:
    """Validate and parse one map payload (never trusts the fixture blindly)."""

    version_raw = payload.get("version")
    try:
        version = int(version_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("event_type_map: version must be an integer") from exc
    if version < 1:
        raise ValueError("event_type_map: version must be >= 1")

    rows_raw = payload.get("rows")
    if not isinstance(rows_raw, list) or not rows_raw:
        raise ValueError("event_type_map: rows must be a non-empty list")

    rows: list[EventTypeRow] = []
    seen_ranks: set[int] = set()
    for raw in rows_raw:
        if not isinstance(raw, dict):
            raise ValueError("event_type_map: each row must be an object")
        try:
            rank = int(raw["rank"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("event_type_map: every row needs an integer rank") from exc
        if rank in seen_ranks:
            raise ValueError(f"event_type_map: duplicate rank {rank}")
        seen_ranks.add(rank)

        keywords_raw = raw.get("keywords")
        if not isinstance(keywords_raw, list) or not keywords_raw:
            raise ValueError(f"event_type_map: row {rank} needs at least one keyword")
        keywords = tuple(
            _require_normalized(value, field=f"row {rank} keyword") for value in keywords_raw
        )
        excludes = tuple(
            _require_normalized(value, field=f"row {rank} exclude")
            for value in (raw.get("excludes") or [])
        )

        hazard = _require_text(raw.get("hazard_class"), field=f"row {rank} hazard_class")
        tier = _require_text(raw.get("impact_tier"), field=f"row {rank} impact_tier")
        if hazard not in CONFIGURED_HAZARD_CLASSES:
            raise ValueError(
                f"event_type_map: row {rank} hazard_class {hazard!r} is not configured"
            )
        if tier not in CONFIGURED_IMPACT_TIERS:
            raise ValueError(f"event_type_map: row {rank} impact_tier {tier!r} is not configured")
        if tier == "IMPACTFUL" and rank > IMPACTFUL_RANK_LIMIT:
            raise ValueError(
                "event_type_map: only the first six families may be IMPACTFUL "
                f"(row {rank} is IMPACTFUL; specs/07 §5.6)"
            )
        rows.append(
            EventTypeRow(
                rank=rank,
                keywords=keywords,
                hazard_class=hazard,
                impact_tier=tier,
                excludes=excludes,
            )
        )

    if [row.rank for row in rows] != sorted(seen_ranks):
        raise ValueError("event_type_map: rows must be ordered by ascending rank")
    impactful = [row.rank for row in rows if row.impact_tier == "IMPACTFUL"]
    if impactful != list(range(1, IMPACTFUL_RANK_LIMIT + 1)):
        raise ValueError(
            "event_type_map: rows 1-6 must be the six IMPACTFUL families "
            f"(got {impactful!r}; specs/07 §5.6)"
        )

    fallback_raw = payload.get("fallback") or {}
    if not isinstance(fallback_raw, dict):
        raise ValueError("event_type_map: fallback must be an object")
    fallback_hazard = str(fallback_raw.get("hazard_class") or DEFAULT_FALLBACK_HAZARD).strip()
    fallback_tier = str(fallback_raw.get("impact_tier") or DEFAULT_FALLBACK_TIER).strip()
    if fallback_hazard != DEFAULT_FALLBACK_HAZARD:
        raise ValueError("event_type_map: fallback hazard_class must be UNKNOWN")
    if fallback_tier != DEFAULT_FALLBACK_TIER:
        raise ValueError("event_type_map: fallback impact_tier must be ADVISORY")

    fixture = payload.get("_fixture") or {}
    if not isinstance(fixture, dict):
        raise ValueError("event_type_map: _fixture must be an object")
    resolved_source = source or str(fixture.get("source") or "").strip()
    if not resolved_source:
        raise ValueError("event_type_map: a source note is required")

    return EventTypeMap(
        version=version,
        source=resolved_source,
        rows=tuple(rows),
        fallback_hazard=fallback_hazard,
        fallback_tier=fallback_tier,
    )


@lru_cache(maxsize=4)
def _load_cached(path_text: str) -> EventTypeMap:
    path = Path(path_text)
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("event_type_map: top-level JSON value must be an object")
    return parse_event_type_map(payload, source=str(path))


def load_event_type_map(path: str | Path | None = None) -> EventTypeMap:
    """Load (and cache) the checked-in map, or an explicit test path."""

    resolved = Path(path) if path is not None else default_event_type_map_path()
    return _load_cached(str(resolved))


def match_event_type(
    alert_type: str | None, *, event_map: EventTypeMap | None = None
) -> EventTypeMatch | None:
    """Return the first hit for ``alert_type``, or ``None`` (unmapped)."""

    return (event_map or load_event_type_map()).match(alert_type)


__all__ = [
    "CONFIGURED_HAZARD_CLASSES",
    "CONFIGURED_IMPACT_TIERS",
    "DEFAULT_FALLBACK_HAZARD",
    "DEFAULT_FALLBACK_TIER",
    "IMPACTFUL_RANK_LIMIT",
    "EventTypeMap",
    "EventTypeMatch",
    "EventTypeRow",
    "default_event_type_map_path",
    "load_event_type_map",
    "match_event_type",
    "normalize_event_type",
    "parse_event_type_map",
]
