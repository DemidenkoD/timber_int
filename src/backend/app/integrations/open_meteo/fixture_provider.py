"""Fixture-backed forecast provider for tests and replay.

Reads checked-in Open-Meteo-shaped JSON from ``src/fixtures/weather/open_meteo``
(override with ``OPEN_METEO_FIXTURE_DIR``). Deterministic: the ingestion
timestamp is injected at construction; this module never reads the clock and
never touches the network. It speaks the canonical ``types`` model used by the
live HTTP provider, so replay and live paths share normalization and provenance.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from .normalize import (
    NormalizationError,
    normalize_forecast_response,
)
from .provider import MAX_FORECAST_HOURS
from .types import (
    PROVIDER_NAME,
    BatchError,
    ForecastBatch,
    ForecastPoint,
    Mode,
    coerce_mode,
)

#: Environment override for the fixture directory (optional).
FIXTURE_DIR_ENV = "OPEN_METEO_FIXTURE_DIR"

#: Default fixture used when the provider is constructed without a filename.
DEFAULT_FIXTURE_FILENAME = "forecast_multi_location.json"


def default_fixture_dir() -> Path:
    """Return the fixture directory, honouring ``OPEN_METEO_FIXTURE_DIR``.

    ``fixture_provider.py`` lives at ``<repo>/backend/app/integrations/
    open_meteo/fixture_provider.py``, so ``parents[4]`` is the repo root. The
    path is absolute and independent of the process working directory.
    """

    override = os.environ.get(FIXTURE_DIR_ENV)
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[4] / "fixtures" / "weather" / "open_meteo"


class FixtureForecastProvider:
    """A :class:`~.types.ForecastProvider` backed by checked-in JSON."""

    def __init__(
        self,
        fixture_dir: str | Path | None = None,
        *,
        fetched_at: datetime,
        filename: str = DEFAULT_FIXTURE_FILENAME,
        mode: Mode | str = Mode.LIVE,
        source: str = PROVIDER_NAME,
        ingestion_run_id: str | None = None,
    ) -> None:
        self._fixture_dir = Path(fixture_dir) if fixture_dir is not None else default_fixture_dir()
        if fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware UTC")
        self._fetched_at = fetched_at.astimezone(UTC)
        self._filename = filename
        self._mode = coerce_mode(mode)
        self._source = source
        self._ingestion_run_id = ingestion_run_id

    @property
    def fixture_path(self) -> Path:
        return self._fixture_dir / self._filename

    def _error_batch(self, code: str, message: str, mode: Mode) -> ForecastBatch:
        return ForecastBatch(
            records=(),
            current={},
            partial=False,
            errors=(BatchError(code=code, message=message),),
            fetched_at=self._fetched_at,
            source=self._source,
            mode=mode,
        )

    def fetch_sync(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int = 72,
    ) -> ForecastBatch:
        """Synchronous fetch using the constructor's mode/run provenance."""

        return self._load(points, horizon_hours, self._mode, self._ingestion_run_id)

    def _load(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int,
        mode: Mode,
        ingestion_run_id: str | None,
    ) -> ForecastBatch:
        """Synchronous fetch used by tests and replay tooling."""

        if not 1 <= horizon_hours <= MAX_FORECAST_HOURS:
            raise ValueError(f"horizon_hours must be between 1 and {MAX_FORECAST_HOURS}")

        resolved_points = tuple(points)
        if not resolved_points:
            return ForecastBatch(
                records=(),
                current={},
                partial=False,
                errors=(),
                fetched_at=self._fetched_at,
                source=self._source,
                mode=mode,
            )

        try:
            raw = self.fixture_path.read_text(encoding="utf-8")
        except OSError as exc:
            return self._error_batch(
                "fixture_missing",
                f"Could not read forecast fixture {self._filename!r}: {exc.strerror or exc}",
                mode,
            )

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            return self._error_batch(
                "fixture_invalid",
                f"Forecast fixture {self._filename!r} is not valid JSON: {exc.msg}",
                mode,
            )

        # Checked-in fixtures carry a top-level ``_fixture`` provenance block;
        # custom bare payloads are accepted unchanged.
        if isinstance(payload, dict) and "_fixture" in payload and "response" in payload:
            payload = payload["response"]

        try:
            result = normalize_forecast_response(
                payload,
                points=resolved_points,
                fetched_at=self._fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
                horizon_hours=horizon_hours,
            )
        except NormalizationError as exc:
            return self._error_batch(exc.code, exc.message, mode)

        if not result.records:
            code = "invalid_timestamp" if result.skipped_records else "invalid_payload"
            return self._error_batch(
                code,
                "fixture contained no usable hourly records",
                mode,
            )

        errors: list[BatchError] = []
        if result.skipped_records:
            errors.append(
                BatchError(
                    code="invalid_timestamp",
                    message=(
                        f"skipped {result.skipped_records} hourly record(s) with invalid timestamps"
                    ),
                    point_ids=result.skipped_point_ids,
                )
            )

        current = {item.point_id: item for item in result.current}
        return ForecastBatch(
            records=result.records,
            current=current,
            partial=bool(errors),
            errors=tuple(errors),
            fetched_at=self._fetched_at,
            source=self._source,
            mode=mode,
        )

    async def fetch(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int = 72,
        mode: Mode | None = None,
        *,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        """Async interface required by :class:`ForecastProvider`.

        Omitted ``mode``/``ingestion_run_id`` keep the constructor defaults;
        explicit values override them for this call (replay wiring).
        """

        resolved_mode = self._mode if mode is None else coerce_mode(mode)
        resolved_run = self._ingestion_run_id if ingestion_run_id is None else ingestion_run_id
        return await asyncio.to_thread(
            self._load,
            points,
            horizon_hours,
            resolved_mode,
            resolved_run,
        )


__all__ = [
    "DEFAULT_FIXTURE_FILENAME",
    "FIXTURE_DIR_ENV",
    "FixtureForecastProvider",
    "default_fixture_dir",
]
