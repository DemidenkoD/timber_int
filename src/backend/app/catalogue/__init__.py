"""Timber catalogue feature package (P1-07, BR-02, C-15).

The module-level ``router`` lives in :mod:`app.catalogue.routes` and is
auto-included by :mod:`app.api.router`; no shared file needs to change.

Design notes:

* Catalogue, distribution and regulatory rows are **broad reference facts**:
  they carry no ``mode`` column (see :mod:`app.models.reference`). The
  operational read is nested under one region
  (``/regions/{region_id}/species``, D-34) and resolves that region in the
  requested namespace (``mode`` default ``LIVE``, D-35), so a mixed-region
  operational view is impossible. The separate admin editor read
  (``/admin/species``, D-37) is global and lists every stored distribution row
  with its region and mode.
* Catalogue presence is never derived from supply or legal eligibility. The
  response carries three distinct blocks — ``presence``, ``supply`` and
  ``legal_eligibility`` — plus informational ``regulatory_references``. Supply
  and legal eligibility are only established by a human compliance review and
  are reported as ``NOT_ASSESSED`` here.
* No occurrence coordinates exist anywhere in this package. Writes reject
  unknown fields (``extra="forbid"``) and the importer rejects any row that
  carries coordinate-like keys, so an exact specimen location cannot be
  smuggled in through a curated file (C-15, BR-02).
* Every mutation (create, update, delete, real import) appends exactly one
  ``audit_logs`` row inside the same route transaction. Dry-run imports write
  nothing, including audit rows.
"""
