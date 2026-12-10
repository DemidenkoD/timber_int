"""Case workflow package (T1-15a/T1-15b, P1-13, specs/03 §6, ADR-0013).

The package is split so the normative domain rules are readable on their own:

* :mod:`app.workflow.matrix` — the transition table from ``specs/03`` §6, its
  role gate and its per-row guard, plus the SoD and close-input rules.
* :mod:`app.workflow.checklist` — the POC checklist ``v1`` (three core items
  that block approval, four advisory warnings), the server-computed ``decision``
  and the derived ``core_missing``/``advisory_warnings`` (D-49/ADR-0017 §1).
* :mod:`app.workflow.schemas` — request bodies (closed where the contract is
  closed) and the evidence/detail response shapes.  ``CaseOut`` is reused from
  ``app.correlation.schemas`` so the frozen ``Case`` shape has one renderer.
* :mod:`app.workflow.service` — transactional writes, audit rows and
  notifications. Functions flush but never commit; the route owns the
  transaction so state, audit and notification commit together (NFR-02).
* :mod:`app.workflow.evidence` — append-only communications, private document
  uploads and compliance reviews (T1-15b).  Under owner D-48 each write requires
  and bumps the case concurrency token (``409 STALE_VERSION`` on a mismatch).
* :mod:`app.workflow.detail` — the ``GET /cases/{id}`` read assembly.
* :mod:`app.workflow.routes` — the HTTP surface, auto-included by
  ``app.api.router``. It also owns the write clocks: a ``REPLAY`` compliance
  review is stamped with the scenario instant plus a monotonic per-case review
  counter, a synthetic ordering stamp that is not wall time.

Evidence bytes live under :mod:`app.storage` (private ``STORAGE_PATH``; no
download route in Phase 1).  No AI import appears anywhere in this package
(Phase 1, C-01).
"""
