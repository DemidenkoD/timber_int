"""Deterministic v0.3 LIVE case seeding (``D-91``/``D-92``/``D-95``).

Eight cases cover the four non-terminal/terminal demo buckets — 2 ``CLOSED``,
2 ``IN_TRANSPORT``, 2 ``IN_PROGRESS`` and 2 ``OPEN`` — spread across the five
operational regions and eight distinct monitoring points and species. The
loader writes the case header, its single species line, the logged contractor
communication and the compliance review where the fixture carries one.

These rows are LIVE facts only. A REPLAY load never clones them: the replay
namespace gets its own synthetic cases through :mod:`app.seed.replay_cases`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.cases.reference import assign_reference
from app.models.cases import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
)
from app.models.enums import (
    SPECIES_LINE_UNIT,
    CommunicationChannel,
    CommunicationDirection,
    Mode,
    OpportunityStatus,
)
from app.priority.schemas import (
    ComponentKey,
    InputUnit,
    MissingPriorityInput,
    PriorityComponent,
    PriorityComponentInput,
    PriorityComponents,
    PriorityWeights,
)
from app.priority.weights import DEFAULT_WEIGHTS
from app.seed.dataset import SeedCaseSeed, SeedDataError, SeedDataset
from app.seed.ids import (
    case_species_line_seed_id,
    communication_seed_id,
    compliance_review_seed_id,
    seeded_case_seed_id,
)

#: The seed loader writes cases before it loads the priority-weight fixture, so
#: a seeded score records the documented bootstrap constant (ADR-0014 §3.1)
#: instead of claiming a table version it never consulted.
_SEED_WEIGHTS = DEFAULT_WEIGHTS

#: Seeded cases in these buckets already have a known contractor, so the loader
#: attributes the fixture's same-region contractor instead of rendering
#: ``UNKNOWN``. ``OPEN``/``IN_PROGRESS`` stay un-awarded on purpose.
_SEED_AWARDED_STATUSES: frozenset[OpportunityStatus] = frozenset(
    {OpportunityStatus.CLOSED, OpportunityStatus.IN_TRANSPORT}
)

#: Which inputs the authored demo score presents per case. Every seeded case has
#: a global stockpile row, so ``STOCK_GAP`` is always present; the alert-derived
#: inputs are present only where the fixture's authored score says so and stay
#: ``NO_LINKED_ALERT`` elsewhere — the seed never invents a provider alert.
_SEED_PRESENT_COMPONENTS: dict[str, tuple[ComponentKey, ...]] = {
    "SEED-LIVE-SAM-AMZ-CEB-001": ("SEVERITY", "STOCK_GAP"),
    "SEED-LIVE-CHN-YUN-NAN-001": ("URGENCY", "STOCK_GAP"),
    "SEED-LIVE-LAT-GULF-COC-001": ("URGENCY", "STOCK_GAP", "FRESHNESS"),
    "SEED-LIVE-CHN-YUN-HUA-001": ("URGENCY", "STOCK_GAP", "FRESHNESS"),
    "SEED-LIVE-LAT-GULF-SPC-001": ("URGENCY", "STOCK_GAP"),
    "SEED-LIVE-IND-WGH-IRW-001": ("URGENCY", "STOCK_GAP"),
    "SEED-LIVE-SAM-AMZ-MAH-001": ("URGENCY", "STOCK_GAP", "FRESHNESS"),
    "SEED-LIVE-SEA-ISL-MER-001": ("URGENCY", "STOCK_GAP", "FRESHNESS"),
}

_SOURCE_FIELDS: dict[ComponentKey, str] = {
    "SEVERITY": "fixtures/seed/cases.json#priority_score",
    "URGENCY": "fixtures/seed/cases.json#priority_score",
    "STOCK_GAP": "fixtures/seed/cases.json#priority_score",
    "FRESHNESS": "fixtures/seed/cases.json#priority_score",
}

_MISSING_UNITS: dict[ComponentKey, InputUnit] = {
    "SEVERITY": "LABEL",
    "URGENCY": "LABEL",
    "STOCK_GAP": "RATIO",
    "FRESHNESS": "HOURS",
}

#: Canonical component order in the stored explanation (ADR-0014 §2.4).
_COMPONENT_ORDER: tuple[ComponentKey, ...] = (
    "SEVERITY",
    "URGENCY",
    "STOCK_GAP",
    "FRESHNESS",
)

_COMPONENT_LABELS: dict[ComponentKey, str] = {
    "SEVERITY": "Severity",
    "URGENCY": "Urgency",
    "STOCK_GAP": "Stock gap",
    "FRESHNESS": "Freshness",
}

#: Fixed server text: the seeded explanation must never imply a provider alert
#: that does not exist (C-01, C-09).
_SEED_INPUT_NOTE = (
    "Authored demo component input for the fictional seed dataset; "
    "no provider alert is linked to a seeded case."
)
_MISSING_DETAIL = "no weather alert is linked to this case"


def _seed_priority_components(case: SeedCaseSeed, computed_at: datetime) -> PriorityComponents:
    """Build the stored v0.3 score explanation for one seeded LIVE case.

    The eight demo cases carry a curated ``priority_score``/``confidence`` in the
    fixture but no provider alert, so this is an authored, reproducible
    explanation: the present components share one normalised value chosen so
    ``weighted_total`` reproduces the fixture score and ``confidence`` is the
    present weight share.  No clock, network or AI is involved.
    """

    present = _SEED_PRESENT_COMPONENTS.get(case.case_key)
    if present is None:
        raise SeedDataError(f"{case.case_key}: no authored priority inputs for this seed case")

    total_weight = float(_SEED_WEIGHTS.sum)
    confidence = round(
        sum(float(_SEED_WEIGHTS.weight_for(key)) for key in present) / total_weight, 4
    )
    if confidence <= 0:
        raise SeedDataError(f"{case.case_key}: authored priority inputs carry no weight")
    normalised = round((float(case.priority_score) / 100.0) / confidence, 4)
    if not 0 <= normalised <= 1:
        raise SeedDataError(
            f"{case.case_key}: authored priority inputs cannot reproduce"
            f" score {case.priority_score} at confidence {confidence}"
        )

    components = [
        PriorityComponent(
            key=key,
            weight=float(_SEED_WEIGHTS.weight_for(key)),
            input_present=key in present,
            normalised=normalised if key in present else None,
            input=PriorityComponentInput(
                source_field=_SOURCE_FIELDS[key],
                source_entity_type=None,
                source_entity_id=None,
                raw="SEED_DEMO" if key in present else None,
                numeric=normalised if key in present else None,
                unit="RATIO" if key in present else _MISSING_UNITS[key],
            ),
            reason_code=None if key in present else "NO_LINKED_ALERT",
            note=_SEED_INPUT_NOTE if key in present else None,
        )
        for key in _COMPONENT_ORDER
    ]
    weighted_total = round(
        sum(
            component.weight * (component.normalised or 0.0)
            for component in components
            if component.input_present
        )
        / total_weight,
        6,
    )
    score = round(100.0 * weighted_total, 2)
    if abs(score - float(case.priority_score)) > 0.005:
        raise SeedDataError(
            f"{case.case_key}: authored priority components produce score {score},"
            f" fixture declares {case.priority_score}"
        )
    if abs(confidence - float(case.confidence)) > 0.0001:
        raise SeedDataError(
            f"{case.case_key}: authored priority components produce confidence {confidence},"
            f" fixture declares {case.confidence}"
        )

    missing_keys = [key for key in _COMPONENT_ORDER if key not in present]
    state = "COMPUTED" if not missing_keys else "PARTIAL"
    rationale = " ".join(
        [
            *(
                f"{_COMPONENT_LABELS[component.key]} {component.normalised:.4f}"
                f" at weight {component.weight:.3f}."
                for component in components
                if component.input_present
            ),
            *(
                f"{_COMPONENT_LABELS[key]} missing: {_MISSING_DETAIL} (NO_LINKED_ALERT)."
                for key in missing_keys
            ),
            f"Weighted total {weighted_total:.6f}; score {score:.2f}; state {state}.",
            "Seeded demo score: the component inputs are authored fixture values for the"
            " fictional dataset; no provider alert is linked to a seeded case.",
            f"Formula priority-v2;"
            f" weights v{_SEED_WEIGHTS.version} ({_SEED_WEIGHTS.source});"
            f" confidence {confidence:.4f}.",
        ]
    )

    return PriorityComponents(
        formula_version="priority-v2",
        weights_version=_SEED_WEIGHTS.version,
        weights_source=_SEED_WEIGHTS.source,
        computed_at=computed_at,
        score_state=state,
        components=components,
        weights=PriorityWeights(**_SEED_WEIGHTS.as_mapping()),
        weighted_total=weighted_total,
        score=score,
        confidence=confidence,
        missing_inputs=[
            MissingPriorityInput(
                component=key,
                reason_code="NO_LINKED_ALERT",
                detail=_MISSING_DETAIL,
            )
            for key in missing_keys
        ],
        rationale=rationale,
    )


def upsert_seeded_live_cases(
    session: Session,
    dataset: SeedDataset,
    *,
    region_ids: dict[str, uuid.UUID],
    point_ids: dict[tuple[str, str], uuid.UUID],
    species_ids: dict[str, uuid.UUID],
    contractor_ids: dict[str, uuid.UUID],
    actor_id: uuid.UUID,
) -> None:
    """Upsert the deterministic LIVE cases into the LIVE namespace only."""

    for case in dataset.cases:
        region_id = region_ids.get(case.region_code)
        if region_id is None:  # pragma: no cover - dataset validation guarantees this
            raise SeedDataError(f"unknown region {case.region_code!r} for seed case")
        point_id = point_ids.get((case.region_code, case.point_name))
        if point_id is None:  # pragma: no cover - dataset validation guarantees this
            raise SeedDataError(f"unknown monitoring point {case.point_name!r} for seed case")
        species_id = species_ids[case.scientific_name]
        contractor_id = (
            contractor_ids.get(case.contractor_name) if case.contractor_name is not None else None
        )

        case_id = seeded_case_seed_id(case.case_key, mode=Mode.LIVE)
        components = _seed_priority_components(case, dataset.reviewed_at)
        case_row = AcquisitionOpportunity(
            id=case_id,
            mode=Mode.LIVE,
            case_key=case.case_key,
            dedup_key=f"SEED-LIVE-{case.case_key}",
            title=case.title,
            region_id=region_id,
            point_id=point_id,
            status=case.status,
            owner_id=actor_id if case.owner_username is not None else None,
            awarded_contractor_id=(
                contractor_id if case.status in _SEED_AWARDED_STATUSES else None
            ),
            priority_score=components.score,
            priority_components=components.model_dump(mode="json"),
            confidence=components.confidence,
            version=1,
            created_at=dataset.reviewed_at,
            updated_at=dataset.reviewed_at,
            closed_at=case.closed_at,
            closure_reason=case.closure_reason,
            confirmation_reference=case.confirmation_reference,
            confirmed_at=case.confirmed_at,
            acquired_volume_m3=case.acquired_volume_m3,
            effort_hours=case.effort_hours,
        )
        existing = session.get(AcquisitionOpportunity, case_id)
        if existing is not None:
            case_row.reference = existing.reference
        else:
            assign_reference(session, case_row, first_species_id=species_id)
        session.merge(case_row)

        session.merge(
            CaseSpeciesLine(
                id=case_species_line_seed_id(case.case_key, case.scientific_name, mode=Mode.LIVE),
                mode=Mode.LIVE,
                opportunity_id=case_id,
                species_id=species_id,
                expected_volume_m3=case.expected_volume_m3,
                acquired_volume_m3=case.acquired_volume_m3,
                unit=SPECIES_LINE_UNIT,
                created_at=dataset.reviewed_at,
            )
        )

        if case.communication_summary is not None:
            session.merge(
                Communication(
                    id=communication_seed_id(case.case_key, mode=Mode.LIVE),
                    mode=Mode.LIVE,
                    opportunity_id=case_id,
                    contractor_id=contractor_id,
                    channel=CommunicationChannel.EMAIL,
                    direction=CommunicationDirection.INBOUND,
                    occurred_at=case.communication_occurred_at,
                    summary=case.communication_summary,
                    body=None,
                    created_by=actor_id,
                    created_at=dataset.reviewed_at,
                )
            )

        if case.compliance is not None:
            session.merge(
                ComplianceReview(
                    id=compliance_review_seed_id(case.case_key, mode=Mode.LIVE),
                    mode=Mode.LIVE,
                    opportunity_id=case_id,
                    checklist_version="v1",
                    items=[
                        {"item": item.item, "status": item.status} for item in case.compliance.items
                    ],
                    decision=case.compliance.decision,
                    reviewer_id=actor_id,
                    decided_at=case.compliance.decided_at,
                    notes=case.compliance.notes,
                    created_at=case.compliance.decided_at or dataset.reviewed_at,
                )
            )


__all__ = ["upsert_seeded_live_cases"]
