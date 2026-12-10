# tests/support — shared test support (T1-01d)

Deterministic, dependency-light helpers used by backend, integration and QA
tests. Standard library + pytest only; this package **must not import
`backend` or `frontend`**, so its own tests run before the application exists.

| Module | Contents |
|---|---|
| `clock.py` | `Clock` protocol, `SystemClock`, `FixedClock` (`now`/`advance`/`set`/`advance_hours`), `iter_hours`/`iter_days`/`iter_intervals`, `parse_utc`/`format_utc` (ISO-8601 `Z`). Naive datetimes raise `NaiveDatetimeError`. |
| `provenance.py` | `validate_external_record`, `validate_business_record`, `validate_record`, structured `ValidationIssue` list, and `assert_provenance` for tests. |
| `fixtures.py` | `FixtureLoader` (JSON-only, sandboxed root, size cap, optional provenance validation), `FixtureRegistry` (duplicate-ID failure), `SyntheticMarker`/`SYNTHETIC`. |
| `builders.py` | Deterministic plain-dict factories for the five regions, points, contractors, demands, warnings and cases. |

## Import convention

Import from the repository root as `tests.support`:

```python
from tests.support.clock import FixedClock
from tests.support.provenance import assert_provenance
from tests.support.fixtures import FixtureLoader, FixtureRegistry
from tests.support.builders import build_alert, build_case
```

`tests/support/__init__.py` makes the package importable; `tests/` itself is an
implicit namespace package, so no `tests/__init__.py` is required. Run pytest
from the repository root. `tests/support/conftest.py` also inserts the
repository root into `sys.path`, so `pytest tests/support` works from any cwd.

If a src/backend/integration `conftest.py` lives outside this package, it should
make the root explicit before importing support modules:

```python
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]  # adjust depth for the file
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
```

Alternatively run tests with `python -m pytest`, which puts the cwd (repo
root) on `sys.path`. Do not install `tests` as a distribution.

## Clock

```python
clock = FixedClock(datetime(2027, 1, 18, tzinfo=timezone.utc))
clock.advance(timedelta(hours=24))
clock.set(datetime(2027, 1, 18, tzinfo=timezone.utc))  # set() needs a datetime, not a str
hours = list(iter_hours(FIXTURE_EPOCH, 72))  # deterministic 72h horizon
```

`advance` takes a non-negative `timedelta`; use `set` to move backwards.
Never call `datetime.now()` in tests — inject a `Clock`.

## Provenance contract

`validate_external_record` requires: `source` (non-empty string), `fetched_at`,
`valid_from`, `valid_to` (ISO-8601 with offset/`Z`, or aware `datetime`), `mode`
∈ `{LIVE, REPLAY}`, `source_record_id`, and `ingestion_run_id` (C-08).

* `source_record_id` may be `null` only with an explicit
  `source_record_id_unknown: true` marker.
* `valid_to > valid_from`; `forecast=True` also requires `valid_from` on the
  UTC hour.
* `ingestion_run_id` is required by default (C-08/docs/specs/03). Pass
  `require_ingestion_run=False` to opt out for records that are not
  ingestion-run derived.
* `mode == "REPLAY"` requires `synthetic: true` unless
  `require_synthetic_in_replay=False` (C-16).
* `validate_business_record` always requires a valid `mode`; plain business
  records need no ingestion run, but pass `require_provenance=True` for
  business records that embed external provenance (that path also requires
  `ingestion_run_id` by default).

Validation returns a list of `ValidationIssue(code, field, message)` and never
raises for bad user data. `assert_provenance` is the test-only raising helper:

```python
assert_provenance(build_alert(), forecast=True)
```

## Fixtures

```python
loader = FixtureLoader("fixtures", max_bytes=1_000_000)
alert = loader.load("warnings/sea-island/alert-0001.json")
records = loader.load_validated("weather/sea-island/s1.json", forecast=True)
```

Paths are relative to the root; absolute paths, `..` escapes, symlink escapes
and non-`.json` files are rejected. `load_validated` accepts one object or an
array of objects and raises `FixtureValidationError` with indexed fields
(e.g. `[1].mode`). It requires `ingestion_run_id` by default; pass
`require_ingestion_run=False` to opt out. Non-finite constants (`NaN`,
`Infinity`, `-Infinity`) are rejected as invalid JSON, and pathologically
nested input raises `FixtureError` rather than leaking `RecursionError`.

```python
registry = FixtureRegistry(loader)
registry.register("s1-alert", "warnings/sea-island/alert-0001.json")
registry.load_validated("s1-alert", forecast=True)
```

Duplicate IDs raise `DuplicateFixtureError`; unknown IDs raise `KeyError`.
Registering resolves the path eagerly, so traversal fails at registration.

Mark invented records explicitly:

```python
from tests.support.fixtures import SYNTHETIC

synthetic_alert = SYNTHETIC.apply(build_alert(mode="REPLAY"))
# -> synthetic: true, synthetic_label: "SYNTHETIC", synthetic_reason: ...
```

`apply` copies the mapping and never mutates the input.

## Builders

```python
build_region("SEA-ISL")
build_point("Pontianak", region_code="SEA-ISL", lat=-0.03, lon=109.33)
build_contractor(
    name="Nusantara Salvage", country="Indonesia", languages=("id-ID",), region_codes=("SEA-ISL",)
)
build_demand(
    "Intsia bijuga",
    region_code="SEA-ISL",
    intended_use="Outdoor decking",
    priority="MEDIUM",
    quantity=60,
    target_date="2027-04-30",
)
build_alert(mode="REPLAY", provider="fixtures", valid_from=FIXTURE_EPOCH)
build_case(region_code="SEA-ISL", demand_id="demand-intsia-bijuga-sea-isl")
```

Defaults are anchored to `FIXTURE_EPOCH = 2027-01-18T00:00:00Z` (docs/specs/11
replay S1) and produce canonical `YYYY-MM-DDTHH:MM:SSZ` strings. Region codes
are limited to `SAM-AMZ`, `LAT-GULF`, `IND-WGH`, `CHN-YUN`, `SEA-ISL`;
contractors carry `fictional: true` and `fictional_marker: "FICTIONAL"`.

Every generated `id` is mode-scoped (`<kind>-<LIVE|REPLAY>-...`), so a LIVE and
a REPLAY builder call never collide (C-04; docs/specs/03 IDs are never reused or
joined across modes). `synthetic` is derived from `mode` when omitted: `False`
for LIVE and `True` for REPLAY, matching C-16; pass it explicitly to override.
`build_case` derives a stable `case_key` from
`sha256(region|trigger|demand|mode)`, so presentation-only changes do not alter
the key.

## Running the self-tests

```bash
uv run --with pytest pytest tests/support -q
# or, with pytest already installed:
pytest tests/support -q
```

No network, database or environment variables are required.
