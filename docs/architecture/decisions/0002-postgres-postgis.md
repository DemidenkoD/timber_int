# ADR-0002 — PostgreSQL + PostGIS as System of Record

**Status:** proposed · **Date:** 2026-12-06

## Context

The system stores hierarchical regions, polygons, monitoring points, forecasts, warnings, cases, evidence metadata and audit records. It needs transactions, constraints, JSONB for provider payloads and structured AI outputs, and geospatial queries for map and region scoping.

## Decision

Use **PostgreSQL 16 + PostGIS** as the single system of record. Use SQLAlchemy + Alembic for models and migrations. Store broad geometries as `geometry(MultiPolygon, 4326)` and provider payloads as `JSONB`. Use unique indexes for idempotency and a `mode` column for live/replay isolation.

## Consequences

Positive:

- ACID transitions for case workflow.
- Native geospatial indexing and queries.
- JSONB for flexible provider/AI payloads without a second datastore.
- Mature backup/restore and Docker support.

Negative:

- PostGIS adds image size and operational knowledge.
- JSONB schemas can drift without validation.
- Single database is a scaling limit.

Mitigations: Pydantic/JSON Schema validation at the boundary, migrations in CI, documented backup/restore.

## Alternatives

- SQLite + SpatiaLite: simpler, but weaker concurrency, geospatial tooling and production parity.
- MySQL: weaker PostGIS-equivalent ecosystem for this use case.
- Separate document store for AI outputs: rejected as unnecessary complexity.
