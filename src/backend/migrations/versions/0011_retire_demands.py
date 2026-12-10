"""retire the procurement demand model (T1-71, ADR-0020 §8.3/§8.4)

Forward-only destructive cutover from the v0.2 order ledger to the v0.3 global
stockpile. ``0010`` remains the additive/backfill half; this revision removes
every remaining demand fact and code seam:

* **preflight** the uniqueness collapse. The old unique key was
  ``(opportunity_id, species_id, demand_id)``, so one case could carry a manual
  line and one demand-matched line for the same species. The new
  ``(opportunity_id, species_id)`` key cannot hold both. The migration fails
  closed with the offending case ids/counts instead of merging or summing stored
  volumes (that would be a silent modification, BR-09). The documented fix is a
  manual merge/removal or a demo-seed reset, then re-run.
* drop ``opportunity_demands``, then ``case_species_lines.demand_id`` (FK, index,
  column) and the old three-column unique; create the two-column unique; drop
  ``procurement_demands``. The demand/order non-native enums become CHECK
  constraints on the dropped tables and disappear with them; the named
  ``DROP TYPE IF EXISTS`` statements keep the migration correct on a database
  where an operator created native types under the same names.
* rename ``priority_weight_versions.demand_priority_weight`` to
  ``stock_gap_weight`` (stored values preserved, no re-seed) and mark every
  stored priority explanation whose ``formula_version`` is not ``priority-v2``
  as unscored (``{}`` / 0 / 0, ADR-0014 R-06, ADR-0020 §5.3).
* delete ``notifications`` rows that point at the retired
  ``PROCUREMENT_DEMAND`` entity. Notifications are not audit records, so no
  audit row is written.

Downgrade is **irreversible** by design: the old rows cannot be restored without
inventing which order a line came from, and an empty recreated schema would not
restore the deleted application code. A rollback is a restore-from-backup of the
pre-``0011`` database (ADR-0020 §8.4), so the downgrade raises the named
``IRREVERSIBLE_DEMAND_RETIREMENT`` error unconditionally.

Revision ID: 0011_retire_demands
Revises: 0010_stockpile_five_state
Create Date: 2026-12-10 09:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011_retire_demands"
down_revision: str | None = "0010_stockpile_five_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The named, actionable preflight failure (ADR-0020 §8.3.1).
DUPLICATE_SPECIES_LINES = "DEMAND_RETIREMENT_DUPLICATE_SPECIES_LINES"
#: The named, unconditional downgrade failure (ADR-0020 §8.4).
IRREVERSIBLE_DEMAND_RETIREMENT = "IRREVERSIBLE_DEMAND_RETIREMENT"

#: Old unique constraint that included the retired ``demand_id`` column.
_OLD_LINE_UNIQUE = "uq_case_species_lines_case_species_demand"
_NEW_LINE_UNIQUE = "uq_case_species_lines_case_species"

#: Names quoted by the v0.1 demand models / 0001 / 0007. They are non-native
#: enums (CHECK constraints) here; the ``DROP TYPE IF EXISTS`` is a harmless
#: no-op on this schema and covers an operator-created native type.
_DEMAND_ENUM_TYPE_NAMES = ("demand_status", "demand_scope", "order_period")


def _duplicate_species_lines(bind: sa.Connection) -> list[tuple[object, object, int]]:
    """Return ``(opportunity_id, species_id, count)`` rows that block the unique collapse."""

    rows = bind.execute(
        sa.text(
            "SELECT opportunity_id, species_id, count(*) AS line_count"
            " FROM case_species_lines"
            " GROUP BY opportunity_id, species_id"
            " HAVING count(*) > 1"
            " ORDER BY opportunity_id, species_id"
        )
    ).all()
    return [(opportunity_id, species_id, int(count)) for opportunity_id, species_id, count in rows]


def _fail_on_duplicate_species_lines(bind: sa.Connection) -> None:
    duplicates = _duplicate_species_lines(bind)
    if not duplicates:
        return
    case_ids = sorted({str(opportunity_id) for opportunity_id, _species_id, _count in duplicates})
    detail = "; ".join(
        f"case {opportunity_id} / species {species_id}: {count} rows"
        for opportunity_id, species_id, count in duplicates
    )
    raise RuntimeError(
        f"{DUPLICATE_SPECIES_LINES}: migration 0011 cannot create the unique"
        " (opportunity_id, species_id) key because case_species_lines contains"
        f" {len(duplicates)} duplicate group(s) across {len(case_ids)} case(s)"
        f" (case ids: {', '.join(case_ids)}). Detail: {detail}."
        " Merge or remove the redundant line(s) by hand (or reset the demo seed)"
        " and re-run the upgrade. The migration never auto-merges or sums stored"
        " volumes (BR-09); the database is unchanged."
    )


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Fail closed before any DDL; PostgreSQL DDL is transactional, so a
    #    raised preflight leaves the database exactly at 0010.
    _fail_on_duplicate_species_lines(bind)

    # 2. Drop the demand contracts, in FK-safe order.
    op.drop_table("opportunity_demands")

    op.drop_index("ix_case_species_lines_demand_id", table_name="case_species_lines")
    op.drop_constraint(
        "fk_case_species_lines_demand_id_procurement_demands",
        "case_species_lines",
        type_="foreignkey",
    )
    op.drop_constraint(_OLD_LINE_UNIQUE, "case_species_lines", type_="unique")
    op.drop_column("case_species_lines", "demand_id")
    op.create_unique_constraint(
        _NEW_LINE_UNIQUE,
        "case_species_lines",
        ["opportunity_id", "species_id"],
    )

    op.drop_table("procurement_demands")
    for type_name in _DEMAND_ENUM_TYPE_NAMES:
        op.execute(sa.text(f'DROP TYPE IF EXISTS "{type_name}"'))

    # 3. Priority rename (values preserved) and the v2 cutover: stored v1 blobs
    #    cite a retired component/entity, so they become the documented
    #    "not scored yet" representation instead of a published stale claim.
    op.alter_column(
        "priority_weight_versions",
        "demand_priority_weight",
        new_column_name="stock_gap_weight",
        existing_type=sa.Numeric(4, 3),
        existing_nullable=False,
    )
    op.execute(
        sa.text(
            "UPDATE acquisition_opportunities"
            " SET priority_components = '{}'::jsonb,"
            "     priority_score = 0,"
            "     confidence = 0"
            " WHERE priority_components ->> 'formula_version' IS DISTINCT FROM 'priority-v2'"
        )
    )

    # 4. Notifications pointing at the retired entity. Notifications are not
    #    audit records, so this deliberate cleanup writes no audit row.
    op.execute(
        sa.text("DELETE FROM notifications WHERE entity_type = 'PROCUREMENT_DEMAND'")
    )


def downgrade() -> None:
    raise RuntimeError(
        f"{IRREVERSIBLE_DEMAND_RETIREMENT}: migration 0011 is forward-only."
        " The retired procurement_demands / opportunity_demands rows and the"
        " case_species_lines.demand_id link cannot be reconstructed without"
        " inventing which order each line came from, and recreating empty tables"
        " would not restore the deleted application code. Roll back by restoring"
        " a pre-0011 database backup; do not recreate the demand schema."
    )
