# ADR-0001 — Modular Monolith, Single Worker

**Status:** proposed · **Date:** 2026-12-06

## Context

The project is a student demo with a small team, a single small VPS or local Docker Compose, a modest dataset, and one optional AI module. The main risks are scope, integration complexity and demo reliability — not scale.

## Decision

Build a **modular monolith**:

- One FastAPI application with explicit domain modules.
- One React frontend.
- One PostgreSQL database.
- One scheduler/worker process using APScheduler.
- No Redis, message broker, microservices or distributed queue in the MVP.

Module boundaries are enforced by package structure, import rules and tests, not by network calls.

## Consequences

Positive:

- Simple deployment and local reproduction.
- Transactional consistency for case transitions.
- Fewer moving parts on presentation day.
- Easy to remove the AI module.

Negative:

- Horizontal scaling is limited; a single worker is a bottleneck.
- Long-running jobs compete with API resources unless carefully bounded.
- Module boundaries can erode without review.

Mitigations: bounded jobs, DB advisory locks, async endpoints for expensive work, reviewer checks on imports, documented scaling path.

## Alternatives

- Microservices: rejected for operational overhead and distributed transactions.
- Serverless functions: rejected for cold starts, local demo complexity and DB connection management.
- Separate ingestion service: deferred until scale requires it.
