"""Shortlist ranking keys and the deterministic total order (ADR-0014 §4.3)."""

from __future__ import annotations

from shortlist_support import (
    API,
    NOW,
    add_capability,
    add_communication,
    add_coverage,
    auth_headers,
    make_case,
    make_contractor,
    make_region,
    make_user,
    principal,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, CoverageLevel, OpportunityStatus
from app.shortlist.service import get_shortlist


def _scenario(db_session: Session):
    region = make_region(db_session, "SEA-ISL")
    case = make_case(db_session, region=region)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    return region, case, admin


def _contractor(
    db_session: Session,
    region,
    name: str,
    *,
    capabilities=("SALVAGE",),
    coverage: CoverageLevel = CoverageLevel.PRIMARY,
    languages=("en",),
    cooperation=None,
):
    contractor = make_contractor(
        db_session,
        name,
        languages=list(languages),
        cooperation=cooperation or {"engagements": 1, "on_time_deliveries": 1, "disputes": 0},
    )
    add_coverage(db_session, contractor, region, coverage)
    for capability in capabilities:
        add_capability(db_session, contractor, capability)
    db_session.commit()
    return contractor


def _eligible_names(client, region, case, admin) -> list[str]:
    response = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    )
    assert response.status_code == 200, response.text
    return [row["name"] for row in response.json()["eligible"]]


def test_capability_match_count_ranks_first(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(db_session, region, "One Capability", capabilities=("SALVAGE",))
    _contractor(
        db_session,
        region,
        "Three Capabilities",
        capabilities=("SALVAGE", "TRANSPORT", "MILLING"),
    )
    _contractor(db_session, region, "Two Capabilities", capabilities=("SALVAGE", "STORAGE"))

    assert _eligible_names(client, region, case, admin) == [
        "Three Capabilities",
        "Two Capabilities",
        "One Capability",
    ]


def test_primary_coverage_ranks_before_secondary(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(db_session, region, "Secondary", coverage=CoverageLevel.SECONDARY)
    _contractor(db_session, region, "Primary", coverage=CoverageLevel.PRIMARY)

    assert _eligible_names(client, region, case, admin) == ["Primary", "Secondary"]


def test_language_match_ranks_before_no_match(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(db_session, region, "No Match", languages=["fr"])
    _contractor(db_session, region, "Tag Match", languages=["en-BZ"])

    response = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    )
    body = response.json()
    assert [row["name"] for row in body["eligible"]] == ["Tag Match", "No Match"]
    assert body["eligible"][0]["language_match"] is True
    assert body["eligible"][0]["matched_languages"] == ["en-BZ"]
    assert body["eligible"][1]["language_match"] is False


def test_positive_cooperation_then_on_time_then_disputes(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(
        db_session,
        region,
        "Disputed",
        cooperation={"engagements": 9, "on_time_deliveries": 9, "disputes": 1},
    )
    _contractor(
        db_session,
        region,
        "Fewer On Time",
        cooperation={"engagements": 5, "on_time_deliveries": 4, "disputes": 0},
    )
    _contractor(
        db_session,
        region,
        "More On Time",
        cooperation={"engagements": 5, "on_time_deliveries": 5, "disputes": 0},
    )

    assert _eligible_names(client, region, case, admin) == [
        "More On Time",
        "Fewer On Time",
        "Disputed",
    ]


def test_lower_workload_ranks_before_busier_contractor(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    busy = _contractor(db_session, region, "Busy")
    _contractor(db_session, region, "Idle")

    active_case = make_case(db_session, region=region, status=OpportunityStatus.IN_PROGRESS)
    add_communication(db_session, case=active_case, contractor=busy, user=admin)

    # A terminal case never counts towards workload.
    closed_case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    add_communication(db_session, case=closed_case, contractor=busy, user=admin)
    db_session.commit()

    response = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    )
    body = response.json()
    assert [row["name"] for row in body["eligible"]] == ["Idle", "Busy"]
    workloads = {row["name"]: row["workload_open_cases"] for row in body["eligible"]}
    assert workloads == {"Idle": 0, "Busy": 1}


def test_name_casefold_then_id_makes_the_order_total(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(db_session, region, "beta")
    _contractor(db_session, region, "Alpha")

    body = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    ).json()
    assert [row["name"] for row in body["eligible"]] == ["Alpha", "beta"]

    # Two contractors with the same name fall back to the unique id.
    first = _contractor(db_session, region, "Same Name")
    second = _contractor(db_session, region, "Same Name")
    body = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    ).json()
    same_ids = [row["contractor_id"] for row in body["eligible"] if row["name"] == "Same Name"]
    assert same_ids == sorted([str(first.id), str(second.id)])


def test_excluded_rows_have_a_total_order_with_same_name(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    first = make_contractor(db_session, "Same Excluded", approval=ApprovalStatus.PENDING)
    add_coverage(db_session, first, region)
    second = make_contractor(db_session, "Same Excluded", approval=ApprovalStatus.PENDING)
    add_coverage(db_session, second, region)
    db_session.commit()

    body = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    ).json()
    excluded_ids = [row["contractor_id"] for row in body["excluded"]]
    assert excluded_ids == sorted([str(first.id), str(second.id)])


def test_eligible_rows_materialise_every_ranking_key(client, db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(
        db_session,
        region,
        "Full Row",
        capabilities=("SALVAGE", "TRANSPORT"),
        cooperation={
            "engagements": 3,
            "on_time_deliveries": 2,
            "disputes": 1,
            "last_engagement": "2026-04-01",
            "note": "Fictional cooperation note",
            "conflict_flag": False,
        },
    )

    body = client.get(
        f"{API}/regions/{region.id}/cases/{case.id}/shortlist",
        headers=auth_headers(admin),
    ).json()
    assert body["ranked_capabilities"] == [
        "SALVAGE",
        "TRANSPORT",
        "MILLING",
        "STORAGE",
        "EXPORT_DOCS",
    ]
    assert body["ranked_by"] == [
        "capability_match_count desc",
        "coverage_level desc",
        "language_match desc",
        "cooperation_positive desc",
        "on_time_deliveries desc",
        "disputes asc",
        "last_engagement desc (nulls last)",
        "engagements desc",
        "workload_open_cases asc",
        "casefold(name) asc",
        "contractor_id asc",
    ]
    row = body["eligible"][0]
    assert row["rank"] == 1
    assert row["capability_match_count"] == 2
    assert row["matched_capabilities"] == ["SALVAGE", "TRANSPORT"]
    assert row["unmatched_capabilities"] == ["MILLING", "STORAGE", "EXPORT_DOCS"]
    assert row["cooperation"]["engagements"] == 3
    assert row["cooperation"]["positive"] is False
    assert row["cooperation"]["last_engagement"] == "2026-04-01"
    assert row["reasons"]
    assert row["fictional"] is True


def test_two_service_runs_with_the_same_clock_are_byte_identical(db_session: Session) -> None:
    region, case, admin = _scenario(db_session)
    _contractor(db_session, region, "Alpha")
    _contractor(db_session, region, "Bravo")
    db_session.commit()

    first = get_shortlist(
        db_session,
        principal(admin),
        region_id=region.id,
        case_id=case.id,
        mode=case.mode,
        now=NOW,
    )
    second = get_shortlist(
        db_session,
        principal(admin),
        region_id=region.id,
        case_id=case.id,
        mode=case.mode,
        now=NOW,
    )
    assert first.model_dump_json() == second.model_dump_json()
    assert [row.contractor_id for row in first.eligible] == [
        row.contractor_id for row in second.eligible
    ]
