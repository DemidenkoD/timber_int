"""Deterministic, sandboxed JSON fixture loading (docs/specs/10 §5).

Fixtures are checked-in JSON only. The loader refuses absolute paths, path
traversal and symlink escapes, enforces a byte cap, and can validate record
provenance before returning data. No network or database access.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .provenance import ValidationIssue, validate_record

DEFAULT_FIXTURE_ROOT = Path("fixtures")
DEFAULT_MAX_BYTES = 1_000_000


def _reject_non_finite(token: str) -> Any:
    """``json.loads`` hook: NaN/Infinity are not valid JSON (docs/specs/10 §5)."""
    raise ValueError(f"non-finite JSON constant {token!r} is not allowed")


class FixtureError(RuntimeError):
    """Base class for fixture loading problems."""


class FixtureNotFoundError(FixtureError, FileNotFoundError):
    """Raised when the requested fixture file does not exist."""


class FixtureValidationError(FixtureError):
    """Raised when a fixture fails provenance validation."""

    def __init__(self, issues: list[ValidationIssue], *, path: str) -> None:
        self.issues = tuple(issues)
        self.path = path
        detail = "; ".join(f"{issue.field}: {issue.message}" for issue in self.issues)
        super().__init__(f"fixture {path!r} failed validation: {detail}")


class DuplicateFixtureError(FixtureError):
    """Raised when a registry ID is registered twice."""


class FixtureLoader:
    """Load checked-in JSON fixtures from a single sandboxed root."""

    def __init__(
        self,
        root: str | Path = DEFAULT_FIXTURE_ROOT,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.root = Path(root)
        self.max_bytes = max_bytes

    def resolve(self, relative_path: str | Path) -> Path:
        """Resolve a fixture path, rejecting escapes and non-JSON files."""
        if not isinstance(relative_path, (str, Path)):
            raise TypeError("relative_path must be str or Path")
        if isinstance(relative_path, Path):
            if relative_path.is_absolute():
                raise FixtureError("absolute fixture paths are not allowed")
            raw = relative_path
        else:
            raw = Path(relative_path)
            if raw.is_absolute():
                raise FixtureError("absolute fixture paths are not allowed")
        if not raw.parts or raw.name in {"", ".", ".."}:
            raise FixtureError(f"invalid fixture path: {relative_path!r}")

        root = self.root.resolve()
        candidate = (root / raw).resolve()
        if candidate == root:
            raise FixtureError("fixture path must name a file, not the fixture root")
        if not candidate.is_relative_to(root):
            raise FixtureError(f"fixture path escapes the fixture root: {relative_path!r}")
        if candidate.suffix.lower() != ".json":
            raise FixtureError(f"only .json fixtures are supported: {relative_path!r}")
        return candidate

    def load(self, relative_path: str | Path) -> Any:
        """Read and parse a JSON fixture (any JSON value)."""
        path = self.resolve(relative_path)
        if not path.is_file():
            raise FixtureNotFoundError(f"fixture not found: {relative_path!r}")
        size = path.stat().st_size
        if size > self.max_bytes:
            raise FixtureError(
                f"fixture {relative_path!r} is {size} bytes, above the {self.max_bytes} byte limit"
            )
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise FixtureError(f"fixture {relative_path!r} is not valid UTF-8") from exc
        try:
            return json.loads(text, parse_constant=_reject_non_finite)
        except json.JSONDecodeError as exc:
            raise FixtureError(
                f"fixture {relative_path!r} is not valid JSON: "
                f"line {exc.lineno}, column {exc.colno}"
            ) from exc
        except ValueError as exc:
            raise FixtureError(
                f"fixture {relative_path!r} contains a non-finite JSON constant: {exc}"
            ) from exc
        except RecursionError as exc:
            raise FixtureError(
                f"fixture {relative_path!r} is nested too deeply to parse as JSON"
            ) from exc

    def load_validated(
        self,
        relative_path: str | Path,
        *,
        kind: str = "external",
        forecast: bool = False,
        require_ingestion_run: bool = True,
        require_provenance: bool = False,
        require_synthetic_in_replay: bool = True,
    ) -> Any:
        """Load a fixture and validate every record's provenance.

        Accepts either a single JSON object or a JSON array of objects.
        """
        data = self.load(relative_path)
        if isinstance(data, Mapping):
            records: list[Any] = [data]
        elif isinstance(data, list):
            records = list(data)
        else:
            raise FixtureValidationError(
                [ValidationIssue("not_object", "record", "fixture must be an object or array")],
                path=str(relative_path),
            )

        issues: list[ValidationIssue] = []
        for index, record in enumerate(records):
            for issue in validate_record(
                record,
                kind=kind,  # type: ignore[arg-type]
                forecast=forecast,
                require_ingestion_run=require_ingestion_run,
                require_provenance=require_provenance,
                require_synthetic_in_replay=require_synthetic_in_replay,
            ):
                issues.append(
                    ValidationIssue(
                        code=issue.code,
                        field=f"[{index}].{issue.field}",
                        message=issue.message,
                    )
                )
        if issues:
            raise FixtureValidationError(issues, path=str(relative_path))
        return data


class FixtureRegistry:
    """Named fixture IDs that fail fast on duplicates."""

    def __init__(self, loader: FixtureLoader | None = None) -> None:
        self.loader = loader if loader is not None else FixtureLoader()
        self._paths: dict[str, str] = {}

    def register(self, fixture_id: str, relative_path: str | Path) -> str:
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be a non-empty string")
        if fixture_id in self._paths:
            raise DuplicateFixtureError(f"duplicate fixture id: {fixture_id!r}")
        # Validate the path eagerly so typos and traversal fail at registration.
        self.loader.resolve(relative_path)
        self._paths[fixture_id] = str(relative_path)
        return fixture_id

    def path_for(self, fixture_id: str) -> str:
        try:
            return self._paths[fixture_id]
        except KeyError as exc:
            raise KeyError(f"unknown fixture id: {fixture_id!r}") from exc

    def load(self, fixture_id: str) -> Any:
        return self.loader.load(self.path_for(fixture_id))

    def load_validated(self, fixture_id: str, **kwargs: Any) -> Any:
        return self.loader.load_validated(self.path_for(fixture_id), **kwargs)

    def ids(self) -> tuple[str, ...]:
        return tuple(self._paths)

    def __contains__(self, fixture_id: object) -> bool:
        return fixture_id in self._paths

    def __len__(self) -> int:
        return len(self._paths)


@dataclass(frozen=True, slots=True)
class SyntheticMarker:
    """Apply the C-16 synthetic label to fixture/demo records.

    Live operational data must never be passed through this helper; it exists
    for seeded demo and replay fixtures where invented data is allowed but
    must be labelled as such.
    """

    label: str = "SYNTHETIC"
    reason: str = "Demo fixture; not observed operational data (C-16)."

    def apply(self, record: Mapping[str, Any]) -> dict[str, Any]:
        data = dict(record)
        data["synthetic"] = True
        data["synthetic_label"] = self.label
        data.setdefault("synthetic_reason", self.reason)
        return data


SYNTHETIC = SyntheticMarker()
