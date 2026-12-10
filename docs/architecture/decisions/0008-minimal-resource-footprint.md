# ADR-0008 — Minimal Resource Footprint for a 4 GB Host

**Status:** accepted (owner, 2026-12-06) · **Date:** 2026-12-06

> Accepted as D-14 in `docs/specs/12-assumptions-and-open-decisions.md` (owner, 2026-12-06).

## Context

Owner decision (2026-12-06): the only available host is a VPS with at most **2 vCPU, 4 GB RAM and 20 GB disk**, no GPU and no managed services. `docs/specs/06` previously assumed 2–4 vCPU / 4–8 GB, which overstated the real budget. Cost and demo reliability both depend on fitting the smallest host, so the ceiling is a deployment constraint, not an optimisation goal. Memory, not CPU, is the binding limit: an OOM kill during the demo is a total failure.

## Decision

Treat the ceiling as hard and design to the minimum resource footprint:

- **Host ceiling:** 2 vCPU, 4 GB RAM, 20 GB disk, no GPU, no managed services assumed (C-18, NFR-09).
- **Full Compose stack** (PostgreSQL + PostGIS, API, worker, Caddy + static frontend): idle steady state ≤ 1.5 GB RSS; peak demo load (ingestion + dashboard/map + case workflow) ≤ 2.5 GB RSS; ≥ 1 GB kept for the OS and page cache. The stack must never be OOM-killed at the 4 GB host limit.
- **PostgreSQL tuned for a small host:** `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25, modest `work_mem` (single-digit MB), bounded connection pool per service.
- **Compose memory limits:** every service has an explicit limit so a runaway job cannot take down the host; the worker is a single instance with single-flight, bounded jobs.
- **Frontend is static:** built at image-build time and served by Caddy; no Node runtime in production.
- **Caches are bounded:** tile, AI and response caches have explicit entry/size caps and eviction; caches are in-process or DB-backed.
- **AI is remote:** Gemini Developer API free tier only. No model weights, no local inference, no GPU.
- **Forbidden without an owner-approved ADR:** Redis or any message broker; Elasticsearch/OpenSearch or other search cluster; a local model runtime or ML framework in the request path; per-request container spawning; a headless browser in production; unbounded in-memory caches; any extra always-on service.

## Consequences

Positive:

- Fits the only available host with margin; predictable demo behaviour.
- No managed services, no extra operations, no additional cost.
- Disk use stays bounded through the retention rules in NFR-04.

Negative:

- No horizontal scaling; a single worker is a bottleneck.
- Small DB page cache means more disk reads under concurrent load.
- A heavyweight dependency (ML framework, browser, JVM client) can break the budget, so dependency choices need review.

Mitigations: pagination and indexes, batched ingestion, bounded caches, single-flight jobs, dependency audit, peak-RSS measurement in the release checklist.

## Alternatives

- **SQLite (+ SpatiaLite):** smaller footprint, but no PostGIS and weaker concurrency, geospatial tooling and production parity than PostgreSQL (ADR-0002); the spec's region/case queries and live/replay isolation assume Postgres.
- **Managed PostgreSQL:** removes tuning burden but adds recurring cost and an external dependency the owner does not have.
- **Redis / message broker:** not needed at this scale; DB advisory locks and in-process single-flight suffice (ADR-0001).
- **Separate ingestion service or search cluster:** extra memory and operational cost with no benefit at demo volume.
- **Local LLM / local embeddings:** model memory exceeds the host budget; AI is remote or absent.
- **Larger host (4–8 GB):** rejected as a default — budget is capped by the owner, and scaling up is an owner decision, not a deployment assumption.

## Verification

- AC-18 acceptance test on the 2 vCPU / 4 GB reference host.
- Peak-RSS measurement of the full Compose stack under demo load in the release checklist (idle ≤ 1.5 GB, peak ≤ 2.5 GB, ≥ 1 GB OS headroom).
- Compose memory limits present and reviewed in the deployment checklist.
- Dependency audit at release for heavyweight packages (ML frameworks, headless browsers, search/JVM clients).
