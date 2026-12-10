"""``CaseOut.priority_components`` is the typed contract shape (ADR-0014 R-06).

A legacy T1-02 row stores ``{}`` and must render as ``null`` ("not scored yet"),
not as an empty object; a scored row must round-trip as ``PriorityComponents``.
"""

from __future__ import annotations

from sqlalchemy.orm import Session
from workflow_support import NOW, make_case, make_region

from app.correlation.service import case_out
from app.models.enums import Mode
from app.priority.schemas import PriorityComponents
from app.priority.scoring import score_case
from app.priority.weights import resolve_weights


def test_legacy_empty_components_serialise_as_null(db_session: Session) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)
    case.priority_components = {}
    case.priority_score = 0
    case.confidence = 0
    db_session.commit()

    rendered = case_out(case, species_lines=(), awarded_contractor=None)
    assert rendered.priority_components is None
    assert rendered.model_dump(mode="json")["priority_components"] is None


def test_scored_components_round_trip_as_the_typed_object(
    db_session: Session,
) -> None:
    region = make_region(db_session)
    case = make_case(db_session, region=region)

    components = score_case(
        computed_at=NOW,
        alerts=(),
        stock_gap=None,
        weights=resolve_weights(db_session, mode=Mode.LIVE, as_of=NOW),
    )
    stored = components.model_dump(mode="json")
    case.priority_components = stored
    case.priority_score = components.score
    case.confidence = components.confidence
    db_session.commit()

    rendered = case_out(case, species_lines=(), awarded_contractor=None)
    assert isinstance(rendered.priority_components, PriorityComponents)
    assert rendered.priority_components.model_dump(mode="json") == stored
    assert rendered.priority_score == components.score
