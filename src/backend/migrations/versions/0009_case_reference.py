"""short case reference + curated species/region codes (T1-57, D-81)

Adds:

* ``timber_species.code`` — curated 3-letter trade code (unique, ``^[A-Z]{3}$``).
* ``regions.short_code`` — stable 3-letter display code, unique per mode.
* ``acquisition_opportunities.reference`` — ``<region>-<species>-<number>``,
  ``NOT NULL`` and unique per mode, backed by two sequences
  (``case_reference_number_live`` / ``case_reference_number_replay``).

The migration is self-contained: it carries the same literal code mapping as the
seed fixtures so it never reads a fixture file. Existing rows are backfilled per
mode by ``(created_at, id)`` with the region short code and the case's first
species line, then each sequence is set past that mode's maximum. A case with no
species line fails the migration with a clear message instead of inventing a
wood code.

Revision ID: 0009_case_reference
Revises: 0008_case_notes
Create Date: 2026-12-07 18:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0009_case_reference"
down_revision: str | None = "0008_case_notes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Curated 3-letter species codes (identical to ``src/fixtures/seed`` and the
#: mapping recorded in ``src/fixtures/seed/README.md``). Collisions resolved
#: explicitly: the two mahoganies (MAH/CUB), the two Spanish cedars (SPC/CEB),
#: the rosewoods (RSW/HRW/HUA/SIR/BUR/IRW), the two agarwoods (AGR/GYR), the
#: two merantis (MER/MRN), the two sandalwoods (RSA/SAN) and the two Chinese
#: mahoganies (MAH/CMA).
SPECIES_CODES: tuple[tuple[str, str], ...] = (
    ("Swietenia macrophylla", "MAH"),
    ("Swietenia mahagoni", "CUB"),
    ("Cedrela odorata", "SPC"),
    ("Cedrela fissilis", "CEB"),
    ("Dalbergia nigra", "RSW"),
    ("Dalbergia retusa", "COC"),
    ("Dalbergia stevensonii", "HRW"),
    ("Dalbergia odorifera", "HUA"),
    ("Dalbergia cochinchinensis", "SIR"),
    ("Dalbergia oliveri", "BUR"),
    ("Dalbergia latifolia", "IRW"),
    ("Pterocarpus santalinus", "RSA"),
    ("Pterocarpus indicus", "NAR"),
    ("Aquilaria malaccensis", "AGR"),
    ("Gyrinops spp.", "GYR"),
    ("Gonystylus spp.", "RAM"),
    ("Tectona grandis", "TEK"),
    ("Intsia bijuga", "MER"),
    ("Shorea spp.", "MRN"),
    ("Dipterocarpus spp.", "KER"),
    ("Santalum album", "SAN"),
    ("Diospyros ebenum", "EBY"),
    ("Phoebe zhennan", "NAN"),
    ("Cinnamomum camphora", "CAM"),
    ("Toona sinensis", "CMA"),
    ("Hevea brasiliensis", "RUB"),
    ("Ochroma pyramidale", "BAL"),
    ("Hymenaea courbaril", "JAT"),
    ("Handroanthus spp.", "IPE"),
    ("Bertholletia excelsa", "BRN"),
)

REGION_CODES: tuple[tuple[str, str], ...] = (
    ("SAM-AMZ", "AMZ"),
    ("LAT-GULF", "GLF"),
    ("IND-WGH", "IND"),
    ("CHN-YUN", "CHN"),
    ("SEA-ISL", "SEA"),
)

SEQUENCES: tuple[str, ...] = (
    "case_reference_number_live",
    "case_reference_number_replay",
)


def _values(rows: tuple[tuple[str, str], ...]) -> str:
    return ", ".join(f"('{left}', '{right}')" for left, right in rows)


def _assert_no_missing_species(connection: sa.Connection) -> None:
    missing = connection.execute(
        sa.text(
            "SELECT count(*) FROM acquisition_opportunities o"
            " WHERE NOT EXISTS ("
            "  SELECT 1 FROM case_species_lines l"
            "  WHERE l.opportunity_id = o.id AND l.mode = o.mode)"
        )
    ).scalar_one()
    if missing:
        examples = connection.execute(
            sa.text(
                "SELECT o.mode, o.case_key FROM acquisition_opportunities o"
                " WHERE NOT EXISTS ("
                "  SELECT 1 FROM case_species_lines l"
                "  WHERE l.opportunity_id = o.id AND l.mode = o.mode)"
                " ORDER BY o.mode, o.created_at, o.id LIMIT 5"
            )
        ).all()
        detail = ", ".join(f"{mode}:{key}" for mode, key in examples)
        raise RuntimeError(
            f"0009_case_reference cannot backfill: {missing} case(s) have no"
            f" species line. First rows: {detail}. Add a species line or clear the"
            " stale cases; do not invent a wood code."
        )


def _assert_codes_present(connection: sa.Connection) -> None:
    missing_regions = connection.execute(
        sa.text("SELECT count(*) FROM regions WHERE short_code IS NULL")
    ).scalar_one()
    if missing_regions:
        codes = (
            connection.execute(
                sa.text("SELECT code FROM regions WHERE short_code IS NULL ORDER BY code")
            )
            .scalars()
            .all()
        )
        raise RuntimeError(
            f"0009_case_reference: {missing_regions} region(s) have no short_code:"
            f" {', '.join(codes)}. Add them to REGION_CODES."
        )
    missing_species = connection.execute(
        sa.text("SELECT count(*) FROM timber_species WHERE code IS NULL")
    ).scalar_one()
    if missing_species:
        names = (
            connection.execute(
                sa.text(
                    "SELECT scientific_name FROM timber_species WHERE code IS NULL"
                    " ORDER BY scientific_name"
                )
            )
            .scalars()
            .all()
        )
        raise RuntimeError(
            f"0009_case_reference: {missing_species} species have no code:"
            f" {', '.join(names)}. Add them to SPECIES_CODES."
        )


def _setval(connection: sa.Connection, sequence: str, mode: str) -> None:
    count = connection.execute(
        sa.text("SELECT count(*) FROM acquisition_opportunities WHERE mode = :mode"),
        {"mode": mode},
    ).scalar_one()
    # ``setval(seq, n, is_called)``: after n backfilled rows the next draw is
    # n + 1; an empty namespace draws 1 first (is_called = false).
    connection.execute(
        sa.text(f"SELECT setval('{sequence}', :value, :is_called)"),
        {"value": max(count, 1), "is_called": count > 0},
    )


def upgrade() -> None:
    connection = op.get_bind()

    # --- timber_species.code ------------------------------------------------
    op.add_column("timber_species", sa.Column("code", sa.String(length=8), nullable=True))
    connection.execute(
        sa.text(
            "UPDATE timber_species AS s SET code = v.code"
            " FROM (VALUES " + _values(SPECIES_CODES) + ") AS v(scientific_name, code)"
            " WHERE s.scientific_name = v.scientific_name"
        )
    )
    op.alter_column("timber_species", "code", existing_type=sa.String(length=8), nullable=False)
    op.create_unique_constraint(op.f("uq_timber_species_code"), "timber_species", ["code"])
    op.create_check_constraint(
        op.f("ck_timber_species_code_format"), "timber_species", "code ~ '^[A-Z]{3}$'"
    )

    # --- regions.short_code -------------------------------------------------
    op.add_column("regions", sa.Column("short_code", sa.String(length=8), nullable=True))
    connection.execute(
        sa.text(
            "UPDATE regions AS r SET short_code = v.short_code"
            " FROM (VALUES " + _values(REGION_CODES) + ") AS v(code, short_code)"
            " WHERE r.code = v.code"
        )
    )
    op.alter_column("regions", "short_code", existing_type=sa.String(length=8), nullable=False)
    op.create_unique_constraint("uq_regions_mode_short_code", "regions", ["mode", "short_code"])

    # --- acquisition_opportunities.reference --------------------------------
    op.add_column(
        "acquisition_opportunities",
        sa.Column("reference", sa.String(length=24), nullable=True),
    )
    _assert_no_missing_species(connection)
    _assert_codes_present(connection)
    connection.execute(
        sa.text(
            "WITH ranked AS ("
            "  SELECT o.id,"
            "         row_number() OVER ("
            "           PARTITION BY o.mode ORDER BY o.created_at, o.id"
            "         ) AS number,"
            "         r.short_code AS short_code,"
            "         fl.species_code AS species_code"
            "  FROM acquisition_opportunities o"
            "  JOIN regions r ON r.id = o.region_id"
            "  LEFT JOIN LATERAL ("
            "    SELECT s.code AS species_code"
            "    FROM case_species_lines l"
            "    JOIN timber_species s ON s.id = l.species_id"
            "    WHERE l.opportunity_id = o.id AND l.mode = o.mode"
            "    ORDER BY l.created_at, l.id"
            "    LIMIT 1"
            "  ) fl ON true"
            ") "
            "UPDATE acquisition_opportunities o"
            " SET reference = ranked.short_code || '-' || ranked.species_code || '-'"
            "                 || lpad(ranked.number::text, 4, '0')"
            " FROM ranked WHERE o.id = ranked.id"
        )
    )
    op.alter_column(
        "acquisition_opportunities",
        "reference",
        existing_type=sa.String(length=24),
        nullable=False,
    )
    op.create_unique_constraint(
        "uq_opportunity_mode_reference",
        "acquisition_opportunities",
        ["mode", "reference"],
    )

    # --- per-namespace counters --------------------------------------------
    for sequence in SEQUENCES:
        op.execute(f"CREATE SEQUENCE {sequence} START WITH 1 NO CYCLE")
    _setval(connection, "case_reference_number_live", "LIVE")
    _setval(connection, "case_reference_number_replay", "REPLAY")


def downgrade() -> None:
    op.drop_constraint("uq_opportunity_mode_reference", "acquisition_opportunities", type_="unique")
    op.drop_column("acquisition_opportunities", "reference")
    for sequence in SEQUENCES:
        op.execute(f"DROP SEQUENCE IF EXISTS {sequence}")
    op.drop_constraint("uq_regions_mode_short_code", "regions", type_="unique")
    op.drop_column("regions", "short_code")
    op.drop_constraint(op.f("ck_timber_species_code_format"), "timber_species", type_="check")
    op.drop_constraint(op.f("uq_timber_species_code"), "timber_species", type_="unique")
    op.drop_column("timber_species", "code")
