# ADR-0009 — Private Local Document Storage

**Status:** accepted (owner, 2026-12-06) · **Date:** 2026-12-06

**Owner confirmation:** accepted 2026-12-06 per D-19 in `docs/specs/12` (resolves OD-08): a private local Docker volume, authorised API routes only, no S3-compatible provider, no public URL.

## Context

Case evidence is the most sensitive data in the platform: contractor permits, transport documents and compliance evidence. The constitution requires synthetic data only (C-07) and treats documents as untrusted data, never instructions (C-12). `docs/specs/06` asks for MIME allow-listing, a 10 MB cap, SHA-256, private storage, no public URL and an upload scan hook; `docs/specs/03` keeps document metadata (`storage_ref`, `sha256`, `sensitivity`, `mode`) in the database and makes documents immutable after upload.

Deployment constraints decide the options: the demo target is local Docker Compose (D-15), and the 4 GB / 2 vCPU / 20 GB ceiling still applies so the stack stays portable (D-14, ADR-0008). There are no managed services, no cloud account and no budget. OD-08 asked where documents live; the owner answered.

## Decision

Store case documents in a **private named Docker volume**, never in the database blob store and never on a public origin.

- **Storage:** a named Docker volume mounted at `STORAGE_PATH` (default `/data/storage`) into the `api` and `worker` services only. The volume is not mounted into `caddy` or any static/web container, so files are never under the web root.
- **Path layout:** files are addressed by relative `storage_ref` = `documents/{mode}/{opportunity_id}/{document_id}{suffix}`, so replay and live namespaces are separated by path and the volume root can move without rewriting rows. Region and case scope are enforced by the API's opportunity lookup, not by the path.
- **Access:** only authorised API endpoints (`GET /documents/{id}/content`, upload, versioned replace). Every read and write passes server-enforced RBAC plus region scope and case access. No directory listing, no static file handler, no signed URLs, no path taken from the client.
- **Integrity:** the DB stores metadata plus `sha256`; the hash is computed on upload and re-verified before serving. Filenames are sanitised; the stored path is never derived from user input beyond the generated `document_id`.
- **Immutability:** documents are immutable after upload. Replacement writes a new `document_id` version and preserves the old file; removal is a soft delete plus audit, and retention/purge follows `docs/specs/06` (`PD-07`). The one exception is the REPLAY namespace: a replay reset deletes the REPLAY `documents` rows and the `documents/REPLAY/**` file tree together (ADR-0017 §2); `documents/LIVE/**` is never touched by a reset.
- **No S3:** no S3-compatible provider, no external object-storage dependency, no outbound document transfer; the AI module never receives file bytes, only document IDs.
- **Caching/streaming:** responses are `Content-Disposition: attachment` with a safe MIME type and `Cache-Control: private, no-store`; range requests are bounded.

## Consequences

Positive:

- Sensitive evidence never leaves the host, satisfies "no public URL" and fits the 4 GB host with no new service (ADR-0008).
- Volume survives `stop`/`restart` and is removed only by the destructive reset path (`app.sh reset`), matching D-16.
- Path-based mode separation gives replay/live isolation with no extra storage backend (ADR-0004).

Negative:

- **Backups are operator-managed:** nightly `pg_dump` plus a volume snapshot; restore must be tested once. There is no provider-side durability or replication.
- No presigned URLs, so downloads always stream through the API and a large file occupies API memory/bandwidth within the ADR-0008 budget.
- The volume is host-local: if the demo moves to another host, the operator must copy the volume; there is no multi-instance story.
- Versioning and soft delete mean disk growth is bounded only by the retention job, not by storage technology.

Mitigations: streamed bounded reads, 10 MB upload cap, retention/purge job, checksum verification, `storage_ref` relative paths, and a documented backup/restore runbook.

## Alternatives

- **S3-compatible free tier (Cloudflare R2, Backblaze B2, MinIO):** real object semantics and presigned URLs, but adds an external dependency, credentials and egress/terms risk, contradicts D-19 ("no outbound document transfer"), and MinIO adds an always-on service and memory the host budget does not have.
- **PostgreSQL `bytea` / blob column:** transactional and backup-coupled with `pg_dump`, but inflates the database, bloats WAL and backups, streams poorly, and makes the 20 GB disk budget and restore times worse. Rejected.
- **Public static hosting / serving files from Caddy's web root:** simplest to implement, but any URL guess or misconfiguration exposes evidence; violates "no public URL" and RBAC-by-default.
- **Host bind mount to a repository subdirectory (e.g. `./storage`):** easy to inspect locally, but leaks into the working tree and image context, risks accidental commits and permission drift, and breaks the "named volume, volume-preserving" lifecycle of D-16. Allowed only as a local override.

## Verification

- No route serves files outside `/api/v1`; the web/Caddy image has no storage mount.
- Acceptance test: unauthenticated, wrong-role and out-of-region requests to a document endpoint return `401`/`403`, not file bytes.
- Upload test: oversized, disallowed-MIME and hash-mismatch cases are rejected; `sha256` round-trips.
- `storage_ref` never contains `..`, an absolute path or a client-supplied name.
- `app.sh stop`/`restart` preserve documents; `app.sh reset` removes them.
