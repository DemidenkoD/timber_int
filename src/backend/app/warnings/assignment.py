"""Point-to-region assignment at ingestion time (ADR-0018 §2).

A provider ``Point`` is a location, not an area. It is assigned to **at most
one** operational region by PostGIS ``ST_Intersects`` against that region's
stored geometry in the same mode. The rule is deliberately narrow:

* candidates are ``active``, ``REGION``-level rows in the batch mode whose
  geometry is valid and already SRID 4326;
* exactly one containing region → that ``region_id``;
* zero containing regions → unassigned (``OUTSIDE_OPERATIONAL_REGIONS``);
* two or more containing regions (overlap or a shared boundary) → unassigned
  (``AMBIGUOUS_OVERLAP``) with candidate codes ordered by ``regions.code``.

There is **no** nearest-centroid, bbox, country-code or first-match fallback:
an uncontained point stays unassigned (C-16, contract §2). A point on the
boundary of exactly one region is inside it because ``ST_Intersects`` includes
boundaries. Assignment never mutates provenance fields (C-08); it is called
inside the ingestion transaction.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.integrations.warnings.types import Mode
from app.models.enums import Mode as DbMode
from app.models.enums import RegionLevel
from app.models.reference import Region


class AssignmentOutcome(StrEnum):
    """Machine-readable result of one point assignment."""

    ASSIGNED = "ASSIGNED"
    OUTSIDE_OPERATIONAL_REGIONS = "OUTSIDE_OPERATIONAL_REGIONS"
    AMBIGUOUS_OVERLAP = "AMBIGUOUS_OVERLAP"


@dataclass(frozen=True)
class Assignment:
    """Outcome of assigning one provider geometry to a region.

    ``region_id`` is ``None`` for zero and for multiple containing regions.
    ``candidates`` is the ordered list of containing ``regions.code`` values
    (stabilised by code; overlap is surfaced, never resolved). ``invalid_regions``
    lists codes skipped because their geometry was invalid or not SRID 4326.
    """

    region_id: uuid.UUID | None
    outcome: AssignmentOutcome
    candidates: tuple[str, ...] = ()
    invalid_regions: tuple[str, ...] = ()


def _geometry_expression(geometry: dict[str, Any]) -> Any:
    """Build the SRID-4326 geometry expression for a validated GeoJSON object."""

    return func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(geometry, sort_keys=True)), 4326)


def _invalid_candidates(session: Session, db_mode: DbMode) -> tuple[str, ...]:
    """Active REGION candidates whose stored geometry cannot be used."""

    rows = session.scalars(
        select(Region.code)
        .where(
            Region.mode == db_mode,
            Region.active.is_(True),
            Region.level == RegionLevel.REGION,
            or_(
                func.ST_SRID(Region.geometry) != 4326,
                func.ST_IsValid(Region.geometry).is_(False),
            ),
        )
        .order_by(Region.code.asc())
    )
    return tuple(rows)


def assign_region(
    session: Session,
    geometry: dict[str, Any] | None,
    *,
    mode: Mode | str,
) -> Assignment:
    """Assign ``geometry`` to one active REGION row in ``mode`` (ADR-0018 §2).

    Uses only ``ST_Intersects`` against the stored operational geometry. A
    missing geometry is unassigned, never guessed. The candidate snapshot is
    read from the database at call time; the caller runs this inside the
    ingestion transaction so a midpoint geometry edit cannot split a batch.
    """

    db_mode = DbMode(Mode(mode).value)
    if geometry is None:
        return Assignment(None, AssignmentOutcome.OUTSIDE_OPERATIONAL_REGIONS)

    point = _geometry_expression(geometry)
    # Materialise usable candidates before the spatial predicate. PostgreSQL
    # does not guarantee WHERE-clause evaluation order, so applying
    # ``ST_IsValid`` and ``ST_Intersects`` in one flat query can let a
    # self-intersecting polygon reach GEOS and raise. The materialized CTE
    # (plus ST_MakeValid as a second guard) keeps a broken region from aborting
    # ingestion (ADR-0018 §2.1.6, reviewer A-N4).
    valid = (
        select(
            Region.id.label("id"),
            Region.code.label("code"),
            Region.geometry.label("geometry"),
        )
        .where(
            Region.mode == db_mode,
            Region.active.is_(True),
            Region.level == RegionLevel.REGION,
            func.ST_SRID(Region.geometry) == 4326,
            func.ST_IsValid(Region.geometry).is_(True),
        )
        .cte("valid_regions")
        .prefix_with("MATERIALIZED")
    )
    rows = session.execute(
        select(valid.c.id, valid.c.code)
        .where(func.ST_Intersects(func.ST_MakeValid(valid.c.geometry), point).is_(True))
        .order_by(valid.c.code.asc())
    ).all()
    invalid = _invalid_candidates(session, db_mode)

    if not rows:
        return Assignment(
            None,
            AssignmentOutcome.OUTSIDE_OPERATIONAL_REGIONS,
            invalid_regions=invalid,
        )
    if len(rows) == 1:
        region_id, code = rows[0]
        return Assignment(
            region_id,
            AssignmentOutcome.ASSIGNED,
            candidates=(code,),
            invalid_regions=invalid,
        )
    return Assignment(
        None,
        AssignmentOutcome.AMBIGUOUS_OVERLAP,
        candidates=tuple(row.code for row in rows),
        invalid_regions=invalid,
    )


__all__ = ["Assignment", "AssignmentOutcome", "assign_region"]
