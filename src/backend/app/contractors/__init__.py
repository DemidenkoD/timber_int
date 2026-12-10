"""Contractor CRM feature package (P1-08, BR-03).

The module-level ``router`` lives in :mod:`app.contractors.routes` and is
auto-included by :mod:`app.api.router`; no other module needs to change. The
package keeps the same layering as the rest of the backend: explicit
request/response schemas, a domain service that flushes but never commits, and
routes that own the transaction boundary.

Contact attempts and replies are stored in the existing
``contractors.cooperation_history`` JSONB document under an append-only
``contacts`` list. ``Communication`` rows require an ``opportunity_id`` and are
therefore only for case-linked communication (T1-15); a directory-level contact
attempt has no case yet. Replies are untrusted external text: they are stored
verbatim, never interpreted, and never placed in audit before/after payloads.
"""
