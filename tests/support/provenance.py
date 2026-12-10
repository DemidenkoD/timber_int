"""Provenance validators for external and business records (C-08, C-16).

Validation is non-throwing by design: user-facing and ingestion checks collect
``ValidationIssue`` objects so callers can surface every problem at once.
Only ``assert_provenance`` (a test helper) raises.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .clock import NaiveDatetimeError, ensure_utc, is_hour_aligned, parse_utc

MODES = frozenset({"LIVE", "REPLAY"})
RecordKind = Literal["external", "business"]


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """A single structured, display-safe validation problem."""

    code: str
    field: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "field": self.field, "message": self.message}

    def __str__(self) -> str:  # pragma: no cover - formatting only
        return f"{self.field}: {self.message} [{self.code}]"


class ProvenanceValidationError(ValueError):
    """Raised by ``assert_provenance`` with all collected issues."""

    def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None:
        self.issues: tuple[ValidationIssue, ...] = tuple(issues)
        super().__init__("; ".join(str(issue) for issue in self.issues) or "invalid provenance")


def _issue(code: str, field: str, message: str) -> ValidationIssue:
    return ValidationIssue(code=code, field=field, message=message)


def _check_mode(record: Mapping[str, Any], issues: list[ValidationIssue]) -> str | None:
    if "mode" not in record:
        issues.append(_issue("missing_field", "mode", "mode is required (LIVE or REPLAY)"))
        return None
    mode = record["mode"]
    if mode not in MODES:
        issues.append(
            _issue("invalid_mode", "mode", f"mode must be one of {sorted(MODES)}, got {mode!r}")
        )
        return None
    return str(mode)


def _check_source(record: Mapping[str, Any], issues: list[ValidationIssue]) -> None:
    source = record.get("source")
    if "source" not in record:
        issues.append(_issue("missing_field", "source", "source is required"))
    elif not isinstance(source, str) or not source.strip():
        issues.append(_issue("invalid_source", "source", "source must be a non-empty string"))


def _check_source_record_id(record: Mapping[str, Any], issues: list[ValidationIssue]) -> None:
    if "source_record_id" not in record:
        issues.append(
            _issue(
                "missing_field",
                "source_record_id",
                "source_record_id is required; when the provider supplies no ID, "
                "include source_record_id: null together with "
                "source_record_id_unknown: true",
            )
        )
        return
    value = record["source_record_id"]
    if value is None:
        if record.get("source_record_id_unknown") is not True:
            issues.append(
                _issue(
                    "missing_source_record_id_marker",
                    "source_record_id",
                    "null source_record_id requires the explicit marker key "
                    "source_record_id_unknown: true (accepted form: "
                    '{"source_record_id": null, "source_record_id_unknown": true})',
                )
            )
        return
    if not isinstance(value, str) or not value.strip():
        issues.append(
            _issue(
                "invalid_source_record_id",
                "source_record_id",
                "source_record_id must be a non-empty string or null with an explicit marker",
            )
        )


def _parse_timestamp(
    record: Mapping[str, Any], field: str, issues: list[ValidationIssue]
) -> datetime | None:
    if field not in record:
        issues.append(_issue("missing_field", field, f"{field} is required"))
        return None
    raw = record[field]
    if raw is None:
        issues.append(_issue("missing_timestamp", field, f"{field} must not be null"))
        return None
    if isinstance(raw, datetime):
        try:
            return ensure_utc(raw)
        except NaiveDatetimeError:
            issues.append(_issue("naive_datetime", field, f"{field} must include a UTC offset"))
            return None
    if isinstance(raw, str):
        try:
            return parse_utc(raw)
        except NaiveDatetimeError:
            issues.append(
                _issue("naive_datetime", field, f"{field} must include a UTC offset or Z suffix")
            )
            return None
        except ValueError:
            issues.append(_issue("invalid_timestamp", field, f"{field} is not ISO-8601: {raw!r}"))
            return None
    issues.append(
        _issue(
            "invalid_timestamp",
            field,
            f"{field} must be an ISO-8601 string or datetime, got {type(raw).__name__}",
        )
    )
    return None


def _validate_fields(
    record: Mapping[str, Any],
    issues: list[ValidationIssue],
    *,
    forecast: bool,
    require_ingestion_run: bool,
    require_synthetic_in_replay: bool,
) -> None:
    mode = _check_mode(record, issues)
    _check_source(record, issues)
    _check_source_record_id(record, issues)

    _parse_timestamp(record, "fetched_at", issues)
    valid_from = _parse_timestamp(record, "valid_from", issues)
    valid_to = _parse_timestamp(record, "valid_to", issues)

    if valid_from is not None and valid_to is not None and valid_to <= valid_from:
        issues.append(
            _issue("validity_order", "valid_to", "valid_to must be strictly after valid_from")
        )
    if forecast and valid_from is not None and not is_hour_aligned(valid_from):
        issues.append(
            _issue(
                "forecast_alignment",
                "valid_from",
                "forecast valid_from must be aligned to the hour in UTC",
            )
        )
    if require_ingestion_run and not record.get("ingestion_run_id"):
        issues.append(
            _issue("missing_ingestion_run", "ingestion_run_id", "ingestion_run_id is required")
        )
    if mode == "REPLAY" and require_synthetic_in_replay and record.get("synthetic") is not True:
        issues.append(
            _issue(
                "replay_not_synthetic",
                "synthetic",
                "REPLAY records must be labelled synthetic: true (C-16)",
            )
        )


def validate_external_record(
    record: Mapping[str, Any],
    *,
    forecast: bool = False,
    require_ingestion_run: bool = True,
    require_synthetic_in_replay: bool = True,
) -> list[ValidationIssue]:
    """Validate provenance on a provider/weather/warning style record.

    ``forecast=True`` additionally enforces hour alignment of ``valid_from``
    (docs/specs/03 §11). ``ingestion_run_id`` is required by default because every
    external fact must carry it (C-08/docs/specs/03); pass
    ``require_ingestion_run=False`` only for legacy imports that are not
    ingestion-run derived. Returns an empty list when the record is valid.
    """
    issues: list[ValidationIssue] = []
    if not isinstance(record, Mapping):
        return [_issue("not_object", "record", f"expected a mapping, got {type(record).__name__}")]
    _validate_fields(
        record,
        issues,
        forecast=forecast,
        require_ingestion_run=require_ingestion_run,
        require_synthetic_in_replay=require_synthetic_in_replay,
    )
    return issues


def validate_business_record(
    record: Mapping[str, Any],
    *,
    require_provenance: bool = False,
    require_ingestion_run: bool = True,
    require_synthetic_in_replay: bool = True,
) -> list[ValidationIssue]:
    """Validate a mutable business record.

    ``mode`` is always required (docs/specs/03 §1) and must be LIVE/REPLAY. Pass
    ``require_provenance=True`` for records that embed provider provenance
    (e.g. an ingested fact copied into a case attachment); the full external
    field set is then validated as well, including ``ingestion_run_id`` unless
    ``require_ingestion_run=False``. Business records without embedded
    provenance are not external facts and do not need an ingestion run.
    """
    issues: list[ValidationIssue] = []
    if not isinstance(record, Mapping):
        return [_issue("not_object", "record", f"expected a mapping, got {type(record).__name__}")]
    if not require_provenance:
        _check_mode(record, issues)
        if (
            record.get("mode") == "REPLAY"
            and require_synthetic_in_replay
            and record.get("synthetic") is not True
        ):
            issues.append(
                _issue(
                    "replay_not_synthetic",
                    "synthetic",
                    "REPLAY records must be labelled synthetic: true (C-16)",
                )
            )
        return issues
    _validate_fields(
        record,
        issues,
        forecast=False,
        require_ingestion_run=require_ingestion_run,
        require_synthetic_in_replay=require_synthetic_in_replay,
    )
    return issues


def validate_record(
    record: Mapping[str, Any],
    *,
    kind: RecordKind = "external",
    forecast: bool = False,
    require_ingestion_run: bool = True,
    require_provenance: bool = False,
    require_synthetic_in_replay: bool = True,
) -> list[ValidationIssue]:
    """Dispatch to the external or business validator."""
    if kind == "external":
        return validate_external_record(
            record,
            forecast=forecast,
            require_ingestion_run=require_ingestion_run,
            require_synthetic_in_replay=require_synthetic_in_replay,
        )
    if kind == "business":
        return validate_business_record(
            record,
            require_provenance=require_provenance,
            require_ingestion_run=require_ingestion_run,
            require_synthetic_in_replay=require_synthetic_in_replay,
        )
    return [_issue("invalid_kind", "kind", f"kind must be 'external' or 'business', got {kind!r}")]


def assert_provenance(
    record: Mapping[str, Any],
    *,
    kind: RecordKind = "external",
    forecast: bool = False,
    require_ingestion_run: bool = True,
    require_provenance: bool = False,
    require_synthetic_in_replay: bool = True,
) -> None:
    """Test helper: raise ``ProvenanceValidationError`` listing every issue."""
    issues = validate_record(
        record,
        kind=kind,
        forecast=forecast,
        require_ingestion_run=require_ingestion_run,
        require_provenance=require_provenance,
        require_synthetic_in_replay=require_synthetic_in_replay,
    )
    if issues:
        raise ProvenanceValidationError(issues)
