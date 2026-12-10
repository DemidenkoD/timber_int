"""RFC 4180 CSV rendering for the case export (ADR-0013 §7).

* UTF-8, comma separated, CRLF line endings, one header row.
* Column order is exactly ``CaseMetricRow`` / ``CASE_METRIC_COLUMNS``.
* No aggregate block: the JSON half of the contract owns that.
* ``severity_override_history`` is one cell holding a compact JSON array (the
  same objects the JSON export returns), so no value is lost and the column
  count stays stable.
* Operator text that starts with ``=``, ``+``, ``-`` or ``@`` is forced into
  quotes so a spreadsheet does not evaluate it as a formula.  Quoting is the
  documented mitigation; the value itself is never rewritten.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from datetime import datetime

from app.export.schemas import CASE_METRIC_COLUMNS, CaseMetricRow

_FORMULA_PREFIXES = ("=", "+", "-", "@")
_LINE_TERMINATOR = "\r\n"


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.isoformat().replace("+00:00", "Z")


def _history_cell(row: CaseMetricRow) -> str:
    """Compact JSON array of the override history (``[]`` when there is none)."""

    return json.dumps(
        [entry.model_dump(mode="json") for entry in row.severity_override_history],
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _encode_cell(raw: str) -> str:
    """Encode one cell, forcing quotes for spreadsheet-formula prefixes."""

    buffer = io.StringIO()
    writer = csv.writer(
        buffer,
        delimiter=",",
        quotechar='"',
        quoting=csv.QUOTE_MINIMAL,
        lineterminator="",
    )
    writer.writerow([raw])
    encoded = buffer.getvalue()
    if raw[:1] in _FORMULA_PREFIXES and not encoded.startswith('"'):
        encoded = '"' + raw.replace('"', '""') + '"'
    return encoded


def _cell(value: object) -> str:
    if value is None:
        raw = ""
    elif isinstance(value, datetime):
        raw = _iso(value)
    else:
        raw = str(value)
    return _encode_cell(raw)


def _row_cells(row: CaseMetricRow) -> list[str]:
    # Fixed decimal places keep the CSV byte-identical for identical rows.
    def number(value: float | None, places: int) -> str:
        return "" if value is None else f"{value:.{places}f}"

    return [
        str(row.case_id),
        row.case_key or "",
        row.reference,
        str(row.region_id),
        row.status.value,
        row.conversion_bucket,
        _iso(row.created_at),
        _iso(row.closed_at),
        number(row.lead_time_hours, 2),
        row.lead_time_basis or "",
        number(row.acquired_volume_m3, 3),
        number(row.effort_hours, 2),
        row.human_severity_override or "",
        row.human_severity_override_raw or "",
        _history_cell(row),
        row.mode.value,
    ]


def render_csv(rows: Sequence[CaseMetricRow]) -> str:
    """Return the complete CSV document (header + one line per case)."""

    lines = [
        ",".join(_encode_cell(name) for name in CASE_METRIC_COLUMNS),
    ]
    for row in rows:
        lines.append(",".join(_cell(value) for value in _row_cells(row)))
    return _LINE_TERMINATOR.join(lines) + _LINE_TERMINATOR


__all__ = ["render_csv"]
