# ADR-0004 — Live/Replay Isolation

**Status:** proposed · **Date:** 2026-12-06

## Context

The demo needs a reproducible seeded scenario that behaves like live data without contaminating real provider data or producing external communication. The brief requires live and replay records to remain isolated, clearly marked and never mixed.

## Decision

Use a single database with a mandatory `mode` column (`LIVE` / `REPLAY`) on every mutable business record and every query scoped by mode.

- Replay uses a fixed scenario clock and versioned fixtures.
- Replay reset deletes only `mode = REPLAY` rows in the scenario namespace.
  Within that namespace the reset is deliberately complete: it also clears
  `REPLAY` audit rows, removes the `REPLAY` evidence tree
  (`documents/REPLAY/**`), and purges the `REPLAY` versioned seed rows
  (`rule_thresholds`, `priority_weight_versions`) so a rerun reproduces the
  scenario exactly. These are the two named, REPLAY-only exceptions to the
  append-only rule (ADR-0017 §2); the older seed-reset exemption for seed-owned
  `rule_thresholds`/`priority_weight_versions` rows (ADR-0010 §3, ADR-0014 §7)
  is separate and unchanged. `LIVE` audit and `LIVE` evidence stay append-only
  and no purge statement can match a `LIVE` row.
- Replay has no outbound transport; communication is simulated and logged.
- IDs remain unique across modes; joins across modes are forbidden by service-layer guards.
- UI shows a persistent `REPLAY` badge and labels synthetic/recorded artifacts.

## Consequences

Positive:

- One schema and one deployment.
- Easy comparison and reset.
- Strong testability.

Negative:

- Every query and index must include `mode`; a missed filter is a defect.
- Reset semantics require careful cascade rules.
- Replay data can be mistaken for live if labels fail.

Mitigations: repository-level mode injection, isolation tests, UI badges, reviewer checklist, no cross-mode foreign keys.

## Alternatives

- Separate databases per mode: stronger isolation, but heavier operations and migrations.
- Separate deployments: rejected for demo complexity.
- In-memory replay only: rejected because case workflow and audit need persistence.
