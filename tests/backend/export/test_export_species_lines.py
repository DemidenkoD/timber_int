"""Export keeps the case total authoritative with species lines (D-40, D-63).

The case-level ``acquired_volume_m3`` is the single export authority; species
lines itemise a case but never add a row or a column, and parsing them into the
aggregate would double count. The second fixture case is deliberately
inconsistent (lines summing to more than the case total) so a regression that
summed lines instead of the case value would produce a different total.
"""

from __future__ import annotations

import csv
import io

from export_support import (
    NOW,
    export,
    make_case,
    make_region,
    make_species,
    make_species_line,
    make_user,
)
from sqlalchemy.orm import Session

from app.export.schemas import CASE_METRIC_COLUMNS
from app.models.enums import OpportunityStatus


def _manager(session: Session, region_ids):
    user = make_user(session, roles=["manager"], region_ids=region_ids)
    session.commit()
    return user


def test_export_ignores_species_lines_and_does_not_double_count(
    client, db_session: Session
) -> None:
    region = make_region(db_session)
    manager = _manager(db_session, [region.id])
    first = make_species(db_session, "Swietenia macrophylla")
    second = make_species(db_session, "Cedrela odorata")

    consistent = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        closed_at=NOW,
        acquired_volume_m3=600,
    )
    make_species_line(db_session, consistent, species=first, acquired_volume_m3=300)
    make_species_line(db_session, consistent, species=second, acquired_volume_m3=300)

    # Legacy/inconsistent row: the lines are NOT the export authority.
    legacy = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        closed_at=NOW,
        acquired_volume_m3=100,
    )
    make_species_line(db_session, legacy, species=first, acquired_volume_m3=250)
    make_species_line(db_session, legacy, species=second, acquired_volume_m3=150)
    db_session.commit()

    response = export(client, manager)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["items"]) == 2  # one row per case, never per line
    by_id = {item["case_id"]: item for item in payload["items"]}
    assert by_id[str(consistent.id)]["acquired_volume_m3"] == 600.0
    assert by_id[str(legacy.id)]["acquired_volume_m3"] == 100.0
    # 600 + 100 (case totals), not 600 + 400 (lines) and not the sum of both.
    assert payload["aggregate"]["acquired_volume_m3_total"] == 700.0
    assert payload["aggregate"]["cohort_size"] == 2
    assert payload["aggregate"]["buckets"]["ACQUIRED"] == 2


def test_csv_export_has_no_species_line_column_or_row(client, db_session: Session) -> None:
    region = make_region(db_session)
    manager = _manager(db_session, [region.id])
    species = make_species(db_session, "Swietenia macrophylla")
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        closed_at=NOW,
        acquired_volume_m3=42,
    )
    make_species_line(db_session, case, species=species, acquired_volume_m3=42)
    db_session.commit()

    response = export(client, manager, format="csv")
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == list(CASE_METRIC_COLUMNS)
    assert len(rows) == 2  # header + one case; the line adds no row
    assert "species" not in " ".join(rows[0]).lower()
