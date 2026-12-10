# Integration tests (weather adapters)

Fixture-backed tests for `src/backend/app/integrations/open_meteo/`. They use
only `pytest` + `httpx` (MockTransport), plus the standard library. There is
**no live network, no database and no AI provider call**.

## Run

From the repository root:

```bash
python -m pytest tests/integration -q
```

If the backend dependencies are not installed, use a throwaway `uv` environment
(do not add pytest/httpx to the repo just for these tests):

```bash
uv run --no-project --with pytest --with httpx \
  python -m pytest tests/integration -q
```

Run just the HTTP adapter contract/normalization suite:

```bash
python -m pytest tests/integration/test_open_meteo_adapter.py -q
```

Tests are synchronous and use `asyncio.run`, so `pytest-asyncio` is not
required. `tests/integration/conftest.py` puts `src/backend/` on `sys.path` so
`app.integrations.open_meteo` imports without installing the package.

## What is covered

- Request contract: allow-listed endpoint, comma-separated coordinates,
  variables, units, `timezone=UTC`, `User-Agent`, and 20-point batching.
- Normalization: five variables, `None`/`null` never becomes `0`, WMO weather
  codes, UTC hour alignment, `valid_to = valid_from + 1h`, provenance and
  deterministic ordering.
- Determinism: the same fixture and injected clock produce identical records.
- Retries: 500/429/timeout retried with backoff; 400 and malformed payloads are
  not retried; bounded attempts.
- SSRF: non-allow-listed base URLs are rejected before any request.
- Partial batches: successful batches are returned, failed point IDs/errors are
  reported and no values are fabricated.
- Malformed payloads, invalid JSON, response-size cap and invalid timestamps.
- Fixture hygiene: every local weather fixture declares `SYNTHETIC` provenance.

## Fixtures

- `src/fixtures/weather/open_meteo_success.json` — two synthetic locations, four
  hourly rows, deliberate nulls.
- `src/fixtures/weather/open_meteo_malformed.json` — one valid location plus a
  deliberately malformed second location; expected structured failure.
- `src/fixtures/weather/open_meteo/` — two-location payloads used by the canonical
  deterministic fixture provider (`FixtureForecastProvider`).

All weather fixtures are **SYNTHETIC**; values must never be presented as live
weather. The `_fixture` block records source, mode, fetch/validity times and a
clear “shape recorded from public API docs; values synthetic” statement.
