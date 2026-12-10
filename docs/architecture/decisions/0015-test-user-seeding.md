# ADR-0015 — Test-User Seeding (D-24 Amendment)

**Status:** accepted (decision record only; no contract change, no migration) · **Date:** 2026-12-06 (owner lock + main verbatim 2026-12-06)

**Basis:** `specs/06` §2 (RBAC matrix) and §3 (auth; D-24 single operator),
`specs/12` D-24 / OD-09 (resolved), owner decision 2026-12-06 (1 user per
region + 1 admin = 6 total, username+password only, POC simplified create,
`users.local` seeds test env), T1-04b reservation in
`.opencode/reservations.json`. Read-only inputs: `src/backend/app/auth/`
(`service.py`, `seed.py`, `types.py`), `src/backend/app/models/system.py`
(`User`), `src/backend/app/models/enums.py` (`UserRole`).

**Scope:** auth seed design only (T1-04b preparation). No `src/` change, no
`specs/` change, no migration, no OpenAPI change, no root-config change from
this record.

**Related:** D-24, OD-09, C-01, C-04, C-06, C-10, C-18, NFR-03, NFR-09, P1-17,
AC-01, AC-09, AC-17, T1-04 (DONE, intact), T1-04b (new, IN PROGRESS on
`timber_t104b` per board row `baseline`).

**Numbering note:** ADR-0014 proposes D-44/D-45/D-46 (contract freeze, owner
review at G2). This record therefore uses the next free id **D-47** and
assumption **A-15** to avoid collision.

## 1. Context

- **D-24 (specs/06 §3, specs/12) is single-operator:** one account seeded from
  `ADMIN_USERNAME`/`ADMIN_PASSWORD`/`ADMIN_ROLES` (dev defaults `admin` /
  `timberINT` / `admin,manager`), Argon2id-hashed at seed, multiple concurrent
  sessions allowed, no anonymous surface, staging must override the default
  password. T1-04 implemented exactly this (`seed_admin` upsert in
  `src/backend/app/auth/service.py`; `python -m app.auth.seed`) and is DONE.
- **Owner decision 2026-12-06** (recorded in the T1-04b reservation) extends
  the demo surface for POC purposes: **6 users total — 1 per region + 1
  admin**, `username + password` only, POC-simplified creation, with a
  `users.local` fixture seeding the **test** environment. The single-operator
  rule as written blocks this: implemented literally, any second account
  contradicts D-24.
- **What the code already gives us:**
  - `User` (`models/system.py:39`) is mode-agnostic (no `ModeMixin`): one
    identity works across LIVE/REPLAY; live/replay isolation (C-04) lives on
    data rows, not on users. Additional demo accounts therefore do not weaken
    namespace separation.
  - `username` is unique (`uq_users_username`), compared lower-cased
    (`normalize_username`); `roles` is a JSON list; `region_ids` is a JSON
    list of UUID strings with the `"*"` cover-all marker (`ALL_REGIONS`,
    `auth/types.py:17`) used only before region reference data exists.
  - `seed_admin` is already idempotent (find-by-username → update in place,
    never duplicate) and never logs the password. The pattern to reuse is
    **upsert by normalized username**.
- **Region vocabulary is fixed:** five operational regions (D-05); the
  working-language table (ADR-0014 §4.4) gives the canonical codes `SAM-AMZ`,
  `LAT-GULF`, `IND-WGH`, `CHN-YUN`, `SEA-ISL`.
- **Hard constraints:** C-10 (no passwords or hashes in the repo, ever);
  NFR-03 §5 (secrets only from environment); C-18/NFR-09 (no new service,
  negligible footprint); C-01 (Phase 1 stays AI-free — seeding is Argon2id
  only).

## 2. Decision (accepted D-47 — owner lock 2026-12-06)

**D-24 is amended, not replaced:** the environment-seeded single operator
remains the default and the only staging/production shape. Additionally, a
**local-only demo set of at most 6 accounts** (1 global admin + 1 per region)
is permitted, seeded exclusively from environment-provided passwords (per-
account `DEMO_PASSWORD_*` plus the existing `ADMIN_PASSWORD`), never from
committed values. Generated-once passwords are REJECTED — one mechanism only
(owner lock 2026-12-06).

### 2.1 The 6-user set (usernames, roles, region scope — no secrets, all LOCKED)

| # | Username (LOCKED 2026-12-06) | Roles (LOCKED) | Region scope |
|---|---|---|---|
| 1 | `admin` (existing D-24 operator, unchanged) | `ADMIN`, `MANAGER` (existing `ADMIN_ROLES` default) | global (`["*"]` → explicit ids once regions exist, per `resolve_region_scope`) |
| 2 | `demo-sam-amz` | `SPECIALIST` | single region `SAM-AMZ` |
| 3 | `demo-lat-gulf` | `SPECIALIST` | single region `LAT-GULF` |
| 4 | `demo-ind-wgh` | `SPECIALIST` | single region `IND-WGH` |
| 5 | `demo-chn-yun` | `SPECIALIST` | single region `CHN-YUN` |
| 6 | `demo-sea-isl` | `SPECIALIST` | single region `SEA-ISL` |

Notes:

- Usernames are LOCKED (owner lock 2026-12-06, main verbatim): `admin` +
  `demo-sam-amz`, `demo-lat-gulf`, `demo-ind-wgh`, `demo-chn-yun`,
  `demo-sea-isl`. Usernames are stored lower-cased and trimmed, so
  the seed must normalise before upsert.
- Regional accounts hold `SPECIALIST` only — LOCKED (separation of duties
  kept). The full case
  lifecycle is still exercisable: the regional specialist does case work, the
  global admin (holding `MANAGER`) approves — preserving separation of duties
  (specs/06 §2: a manager cannot approve a case they own when segregation is
  enabled). Granting regional accounts `MANAGER` as well is REJECTED per the
  owner lock (see §6).
- Region scope is **operational and keyed by code** (amended 2026-12-06,
  ADR-0017 §5). The seed resolves each code to the LIVE region UUID at seed time
  and stores that explicit UUID; `users.region_ids` is only the **storage form**,
  never the authorization vocabulary, and codes are never stored in it.
  Authorization resolves the stored ids to their `Region.code` and accepts every
  region with that code in **both** `LIVE` and `REPLAY` (the namespaces use
  different UUIDs for the same code), applied at principal resolution
  (`get_current_user`) and at token minting (login/refresh) so an older token
  cannot leave an account on LIVE-only scope. Fail closed: `"*"` is unrestricted
  and never expanded, an empty scope stays empty, an unknown or malformed id
  grants nothing, and the expansion never widens beyond the supplied codes.
  Region reference data still precedes the regional seed (T1-03 ordering).
- `POC simplified create` means the T1-04b creation path takes
  `username + password` only (roles and single-region scope are fixed by the
  seed table above, display name defaults to the username). No extra profile
  fields, no self-registration, no role choice from client input (C-06).

### 2.2 Password sourcing (C-10 — env-only, LOCKED)

- **No password, password hash, or token is ever committed** — not in the ADR,
  not in `users.local`, not in fixtures, not in logs (C-10, NFR-03 §5).
- Passwords arrive **only** via environment variables, one per account —
  LOCKED (owner lock 2026-12-06, one mechanism):
  `DEMO_PASSWORD_SAM_AMZ`, `DEMO_PASSWORD_LAT_GULF`, `DEMO_PASSWORD_IND_WGH`,
  `DEMO_PASSWORD_CHN_YUN`, `DEMO_PASSWORD_SEA_ISL` (plus the existing
  `ADMIN_PASSWORD` for `admin`). Generated-once-at-seed passwords are
  explicitly REJECTED per the owner lock; supporting both mechanisms is
  likewise rejected (two secret paths = two audit surfaces).
- `users.local` (the test-env fixture named in the owner decision) is
  **password-free**: usernames, roles and region codes only — the same shape
  as §2.1. Its locked path is
  `src/fixtures/auth/users.local.example.json`. The test harness supplies
  passwords at runtime exactly as production supplies `ADMIN_PASSWORD`.
- Argon2id remains the only hash (NFR-03); no weaker demo hash.

### 2.3 Seed idempotency and scope guard

- **Upsert by normalized username, never delete.** Each seed run finds the row
  by `normalize_username` and updates hash/roles/display name/region scope/
  `active` in place; a missing row is created; no row is ever deleted and rows
  outside the 6-user set are never touched. Mirrors `seed_admin` semantics.
- **Scope guard:** only the global `admin` may hold `["*"]` (or, once regions
  exist, the full explicit id list). Regional accounts store exactly one LIVE
  region UUID. If a region code does not resolve (regions not seeded yet —
  T1-03 ordering), the seed **fails closed** for that account (error, no row
  with a guessed or wildcard scope), because an empty scope must render as
  "no access", never as all-clear (specs/12 §6).
- Seed ordering dependency: region reference data (T1-03) precedes test-user
  seeding; on a fresh install the regional accounts cannot be seeded before
  regions exist (unlike `admin`, which legitimately uses the `"*"` marker).
- **CLI scope (LOCKED):** `python -m app.auth.seed --demo` seeds the demo
  set; a bare `python -m app.auth.seed` invocation stays admin-only (D-24
  operator only, unchanged T1-04 behaviour).
- Seeding writes no audit row per account creation beyond what T1-04 already
  does; any new audit event would be T1-04b's design choice, not this ADR's.

### 2.4 Task boundary: T1-04 DONE intact, T1-04b as new work

- **T1-04 stays DONE.** Its evidence rows (auth backend, migration `0002`,
  33 tests, AC-01/AC-09 traceability) are untouched by this record.
- The 6-user set, the `users.local` fixture and the POC creation path are
  **new implementation task T1-04b** (IN PROGRESS on `timber_t104b` per board
  row `baseline`, implementation lane, owned paths `src/backend/app/auth/`
  test-user seeding only + password-free fixture at
  `src/fixtures/auth/users.local.example.json` +
  `tests/backend/auth/test_test_users.py`).
  T1-04b must conform to this ADR as accepted (D-47 owner lock 2026-12-06).

## 3. Spec deltas the orchestrator must apply (do not edit specs from here)

**a. `specs/12` — confirmed decision (accepted D-47, owner lock 2026-12-06):**

```text
| D-47 | D-24 is amended: the env-seeded single operator remains the default and
the only staging/production shape; an optional local-only demo set of at most
6 accounts (global admin + demo-sam-amz, demo-lat-gulf, demo-ind-wgh,
demo-chn-yun, demo-sea-isl, each SPECIALIST single-region) may be seeded from
per-account env passwords DEMO_PASSWORD_SAM_AMZ, DEMO_PASSWORD_LAT_GULF,
DEMO_PASSWORD_IND_WGH, DEMO_PASSWORD_CHN_YUN, DEMO_PASSWORD_SEA_ISL (plus
ADMIN_PASSWORD). Generated-once passwords rejected; one mechanism only. No
password or hash is ever committed (C-10). Password-free fixture at
src/fixtures/auth/users.local.example.json. CLI python -m app.auth.seed
--demo (bare invocation stays admin-only). Seed is upsert-by-username and
never deletes; only the global admin may hold ["*"]. T1-04 stays DONE; the
set is built under new task T1-04b. | Architect, 2026-12-06 (owner lock +
main verbatim 2026-12-06; owner review at G2) |
```

**b. `specs/12` §7 ADR index — add:**
`| 0015-test-user-seeding.md | D-24 amendment: optional local-only 6-user demo set, password sourcing, idempotent seed, scope guard (T1-04b). |`

**c. `specs/12` §4 assumptions — add:**

```text
| A-15 | T1-04b demo set in ADR-0015 §2.1 is LOCKED (usernames, SPECIALIST-only
roles, 5x DEMO_PASSWORD_* + ADMIN_PASSWORD env-only, fixture path
src/fixtures/auth/users.local.example.json, --demo CLI); if a later owner
decision changes the set, RBAC/AC-09 evidence is re-run for the changed
account. | Regional RBAC tests reference the changed account; nothing else
changes. |
```

**d. `specs/06` §3 (one-line clarification, same meaning) — append:**
"D-47: the single operator above is the default; an optional local-only demo
set (admin + demo-sam-amz, demo-lat-gulf, demo-ind-wgh, demo-chn-yun,
demo-sea-isl, each SPECIALIST single-region, username+password POC,
per-account DEMO_PASSWORD_* env-only, upsert-by-username, global scope
restricted to admin, password-free fixture at
src/fixtures/auth/users.local.example.json, CLI --demo with bare invocation
admin-only) is seeded under T1-04b and never carries committed secrets."

**e. `docs/specs/07` / `docs/specs/09`** — no change. No provider limit or
Gemini behaviour is touched by this record.

**f. `specs/12` — cross-reference (2026-12-06):** the §2.1 region-scope
amendment (scope is operational and keyed by code across LIVE and REPLAY) is
recorded as **D-53** in ADR-0017 §7; `specs/06` §3 needs no change (the token
still carries `region_ids`, now the expanded set).

## 4. Consequences

Positive: demos and E2E can exercise region scoping with five distinct
single-region logins plus a global admin, without sharing one credential;
separation of duties stays demonstrable (specialist works, admin/manages
approves); the seed pattern reuses the reviewed `seed_admin` upsert; C-10 is
structurally enforced (password-free fixture + env-only secrets); no new
table, migration, endpoint, service or dependency — NFR-09/C-18 unaffected.

Negative: 6 accounts instead of 1 widen the credential surface on any host
where they exist (mitigated: local/test only, staging overrides all six or
does not seed them at all); the AC-09 test matrix grows (§5); secret supply
is env-only per the owner lock (generated-once rejected — one mechanism);
regional seed now depends on T1-03 region ordering.

## 5. Verification (AC-09 test burden)

T1-04b must extend, not rewrite, the T1-04 evidence (`tests/backend/auth/`,
AC-01/AC-09). Recommended bounded matrix instead of a full 6 × roles ×
regions combinatorial explosion:

- login + refresh + logout per new account (fixture-supplied password);
- region-scope denial (**D-54 split**): an authenticated caller with the wrong
  role, or an out-of-scope region for a case that **exists**, receives `403`
  (specs/06: "Direct API calls receive 403 for unauthorized actions"); an
  unknown id, or a case that exists only in the other namespace (`LIVE` id used
  with `mode=REPLAY` or vice versa), receives `404`. The split is the rule:
  `403` never means "not found", and `404` is not used to hide an authorization
  failure on an existing case.
- region scope reaches the same region **code** in `REPLAY` for an account
  stored with a LIVE id, and the expansion never widens the account's codes
  (ADR-0015 §2.1 as amended, ADR-0017 §5);
- global admin still reaches all regions; regional account never holds `"*"`;
- seed rerun is idempotent (same 6 usernames, no duplicates; rerun with a
  changed password updates the hash and the old password stops working);
- seed never deletes: a locally created 7th account survives a reseed;
- `users.local` example file contains no `password`/`password_hash`/token
  field (static grep assertion — C-10 regression test);
- direct-API RBAC probes (AC-09's "calls a restricted mutation directly")
  cover at least: specialist attempting admin-only mutation → `403`,
  cross-region mutation on an existing case → `403`, unknown case id or a case
  in the other namespace → `404`, own-region lifecycle → success (D-54).

## 6. Alternatives considered

- **Keep strict single-operator (reject the owner decision):** contradicts the
  2026-12-06 owner instruction. Rejected.
- **Reopen T1-04 instead of new T1-04b:** rewrites DONE evidence and blurs
  what G1 accepted. Rejected; T1-04 stays DONE.
- **Regional accounts hold SPECIALIST + MANAGER:** lets one login run the full
  lifecycle per region, but weakens the separation-of-duties demo and doubles
  the approval-path matrix. REJECTED per owner lock 2026-12-06 (SPECIALIST
  only, SoD kept).
- **Commit demo passwords for convenience:** violates C-10 outright. Rejected.
- **Delete-and-reseed (`seed reset` semantics for users):** would destroy
  locally created accounts and their sessions. Rejected; upsert-only.
- **Support both env passwords and generated-once:** two secret paths, two
  audit surfaces. Rejected; exactly one (env-only per owner lock).
- **Generated-once passwords as the mechanism:** REJECTED per owner lock
  2026-12-06 (env-only `DEMO_PASSWORD_*` + `ADMIN_PASSWORD` is the single
  mechanism).
- **One shared regional password:** a leaked demo credential compromises five
  accounts at once. Rejected; one password per account.

## 7. Risks and unknowns

- **R-01 — credential sprawl on shared hosts.** Six passwords must all be
  overridden on staging; a staging host seeded with dev defaults is a
  finding, not a convenience. Mitigation: staging seeds `admin` only unless
  the owner explicitly requests the demo set with fresh secrets.
- **R-02 — AC-09 matrix growth.** Each account adds login/scope/denial cases;
  an unbounded matrix slows CI. Mitigation: the bounded representative matrix
  in §5 (one home region + one foreign region + admin per role class).
- **R-03 — T1-03 ordering.** Regional seed fails closed without region rows;
  `./app.sh start` on an empty DB must seed regions before users or leave
  regional accounts absent with a clear error — T1-04b + orchestrator to
  define the exact order.
- **Unverified facts (no `context7`/provider claim in this record; the
  following were not re-read here and are marked unverified):** the exact
  `.env.example` dev-default values for the five `DEMO_PASSWORD_*` lines
  (names themselves are LOCKED; values are the spec/contract lane's proposal
  following the `ADMIN_PASSWORD=timberINT` precedent); whether
  `ADMIN_DISPLAY_NAME` has a default; the T1-04 test count at HEAD (33 at the
  time of the traceability row). Locked and therefore no longer unverified:
  the six usernames, SPECIALIST-only roles, the env-only mechanism
  (`DEMO_PASSWORD_SAM_AMZ`, `DEMO_PASSWORD_LAT_GULF`,
  `DEMO_PASSWORD_IND_WGH`, `DEMO_PASSWORD_CHN_YUN`,
  `DEMO_PASSWORD_SEA_ISL` + `ADMIN_PASSWORD`), the fixture path
  `src/fixtures/auth/users.local.example.json`, and the `--demo` CLI shape.
  Nothing in §2 depends on the remaining unverified values.

## Addendum — D-106 (2026-12-10): passwords move to `users.local`

The owner replaced the env-only password mechanism above with one local file.
Everything in this ADR about **idempotent upsert by username**, **Argon2id as
the only hash**, **SPECIALIST-only region scope for the demo rows**, and
**secrets never logged or committed** still holds. What changes:

- **Source of truth.** Repository-root `users.local` (gitignored) is the only
  place an account or its password is defined:
  `{version: 1, users: [{username, display_name, roles, region_code, password}]}`.
  `users.local.example` is the committed template with empty passwords.
  `USERS_SEED_FILE` (Compose: `/users.local`) moves the path; `SEED_USERS`
  (default `true`) gates the boot seed.
- **Roles.** `admin`, `manager`, `specialist`; any row may carry more than one.
  The demo `admin` row keeps `admin` + `manager`, so the manager-only question
  can be exercised without another account.
- **Retired.** `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_ROLES`,
  `ADMIN_DISPLAY_NAME`, the five `DEMO_PASSWORD_*` variables, `--demo`,
  `app/auth/demo_seed.py` and `src/fixtures/auth/users.local.example.json`
  (D-102: delete, do not shim).
- **E2E.** The harness reads the admin row from the same file; explicit
  `E2E_ADMIN_USERNAME`/`E2E_ADMIN_PASSWORD` still override.
- **Deviation accepted.** Plaintext passwords exist in a local file by owner
  decision for the POC; only Argon2id hashes reach the database, the file is
  gitignored, and the owner rotates the password per host.
