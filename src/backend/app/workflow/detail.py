"""Case detail read surface: ``GET /cases/{id}`` (T1-15b).

The read assembles the frozen ``Case`` shape (via
:func:`app.correlation.service.case_out`) plus the case's evidence and links in
one response.  Everything is mode-scoped through the case; a ``LIVE`` case never
returns a ``REPLAY`` child even if one was written against the same id by hand.

Ordering is deterministic and documented:

* ``communications`` — ``occurred_at`` desc, then ``id`` desc (newest event
  first, independent of when it was logged);
* ``documents`` — ``uploaded_at`` desc, then ``id`` desc (newest evidence
  first);
* ``compliance_reviews`` — ``created_at`` desc (newest first; a REPLAY
  submission is stamped one second later than every existing review on the
  case, so submission order is recoverable), then the matrix content key
  (decision, checklist version, full ``(code, status)`` tuples) for rows that
  share one instant. The guard's newest group is therefore the leading run of
  rows; each review exposes the derived ``core_missing``/``advisory_warnings``
  from the checklist module;
* ``compliance_checklist`` — the v1 ``{version, core[], advisory[]}`` block, the
  single source of truth for the UI checklist popup (D-49);
* ``linked_alerts`` — warning ``id`` ascending, the order published in
  ``docs/contracts/openapi.yaml`` (``CaseDetail.linked_alerts``), so a re-read
  of unchanged data is byte-identical. Only alerts in the case's mode are
  joined; a hand-written cross-mode link is never projected;
* the id arrays are ascending by id.

Phase 1 returns every row: the demo volume is small and there is no nested
paging in the contract.  No document bytes and no ``storage_ref`` are exposed
(NFR-03: no download route in Phase 1).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.correlation.service import case_read
from app.models.cases import (
    AcquisitionOpportunity,
    Communication,
    Document,
    OpportunityAlert,
)
from app.models.enums import Mode
from app.models.weather import WeatherAlert
from app.workflow import checklist, matrix
from app.workflow.evidence import (
    communication_out,
    compliance_review_out,
    document_out,
)
from app.workflow.schemas import CaseDetail, LinkedAlertOut


def case_detail(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    mode: Mode | None = None,
) -> CaseDetail:
    """Assemble the case, its evidence and its links (mode-scoped through case).

    ``mode`` is the optional query parameter of ``GET /cases/{id}``. A case id is
    globally unique, so the row itself supplies the mode; when the caller also
    names a different mode the case is reported ``404``, exactly like the other
    mode-scoped reads (a LIVE id is not a REPLAY resource). Omitting the
    parameter keeps the historical behaviour: the row's mode is returned.
    """

    if mode is not None and case.mode is not mode:
        raise NotFound("Case not found")

    communications = session.scalars(
        select(Communication)
        .where(
            Communication.opportunity_id == case.id,
            Communication.mode == case.mode,
        )
        .order_by(Communication.occurred_at.desc(), Communication.id.desc())
    )
    documents = session.scalars(
        select(Document)
        .where(
            Document.opportunity_id == case.id,
            Document.mode == case.mode,
        )
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
    )
    trigger_alert_ids = session.scalars(
        select(OpportunityAlert.alert_id)
        .where(OpportunityAlert.opportunity_id == case.id)
        .order_by(OpportunityAlert.alert_id)
    )
    contractor_ids = session.scalars(
        select(Communication.contractor_id)
        .where(
            Communication.opportunity_id == case.id,
            Communication.mode == case.mode,
            Communication.contractor_id.is_not(None),
        )
        .distinct()
        .order_by(Communication.contractor_id)
    )
    # Read-only provenance of every linked warning. The mode predicate is on the
    # joined alert, not on the link row: OpportunityAlert has no mode column, so
    # this is what keeps a hand-written cross-mode link out of the response.
    # The (opportunity_id, alert_id) unique constraint means the join cannot
    # duplicate a row.
    linked_bookings = session.execute(
        select(OpportunityAlert.relationship, WeatherAlert)
        .join(WeatherAlert, WeatherAlert.id == OpportunityAlert.alert_id)
        .where(
            OpportunityAlert.opportunity_id == case.id,
            WeatherAlert.mode == case.mode,
        )
        .order_by(
            WeatherAlert.id,
        )
    ).all()

    base = case_read(session, case)
    return CaseDetail(
        **base.model_dump(),
        communications=[communication_out(row) for row in communications],
        documents=[document_out(row) for row in documents],
        compliance_reviews=[
            compliance_review_out(row) for row in matrix.reviews_for(session, case)
        ],
        compliance_checklist=checklist.checklist_definition(),
        linked_alerts=[
            LinkedAlertOut(
                id=alert.id,
                provider=alert.provider,
                source_record_id=alert.source_record_id,
                headline=alert.headline,
                alert_type=alert.alert_type,
                relationship=relationship,
                region_id=alert.region_id,
            )
            for relationship, alert in linked_bookings
        ],
        trigger_alert_ids=[uuid.UUID(str(value)) for value in trigger_alert_ids],
        contractor_ids=[uuid.UUID(str(value)) for value in contractor_ids],
        confirmation_reference=case.confirmation_reference,
        confirmed_at=case.confirmed_at,
    )


__all__ = ["case_detail"]
