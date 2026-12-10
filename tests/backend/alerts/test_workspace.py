"""Workspace impact lens, hidden counts, windows and lens invariance (AC-24)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from alerts_support import (
    API,
    NOW,
    add_case,
    add_internal_alert,
    add_official_alert,
    add_review,
    add_stockpile,
    make_species,
    make_threshold,
)
from sqlalchemy import func, select

from app.models.cases import AcquisitionOpportunity
from app.models.enums import (
    Mode,
    OpportunityStatus,
    WarningStatus,
)
from app.models.weather import WeatherAlert

WINDOW = {"as_of": NOW.isoformat()}


def _workspace(client, headers, region_id, **params):
    return client.get(
        f"{API}/regions/{region_id}/workspace",
        headers=headers,
        params={**WINDOW, **params},
    )


def _scenario(db, dataset):
    """Three impactful + two advisory + one overlay + one unclassified alert.

    Plus one future impactful alert (now + 36 h) and one terminal row that the
    workspace must ignore.
    """

    impactful = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-IMPACT",
        hazard_class="WIND",
        impact_tier="IMPACTFUL",
    )
    advisory = make_threshold(
        db,
        dataset.live_region,
        mode=Mode.LIVE,
        rule_id="SAM-ADV",
        hazard_class="WIND",
        impact_tier="ADVISORY",
    )
    internal_impactful = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=impactful,
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=12),
    )
    internal_advisory = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=advisory,
        valid_from=NOW - timedelta(hours=2),
        valid_to=NOW + timedelta(hours=12),
    )
    official_impactful = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Heavy Rain",
        provider="inmet",
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=12),
    )
    official_advisory = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Rain",
        provider="inmet",
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=12),
    )
    official_unmapped = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Volcanic Eruption",
        provider="inmet",
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=12),
    )
    official_overlay = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Tropical Cyclone",
        provider="gdacs",
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=12),
    )
    future_impactful = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Wildfire",
        provider="inmet",
        valid_from=NOW + timedelta(hours=36),
        valid_to=NOW + timedelta(hours=48),
    )
    terminal = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Heavy Rain",
        provider="inmet",
        status=WarningStatus.EXPIRED,
        valid_from=NOW - timedelta(hours=20),
        valid_to=NOW - timedelta(hours=10),
    )
    db.commit()
    return {
        "internal_impactful": internal_impactful,
        "internal_advisory": internal_advisory,
        "official_impactful": official_impactful,
        "official_advisory": official_advisory,
        "official_unmapped": official_unmapped,
        "official_overlay": official_overlay,
        "future_impactful": future_impactful,
        "terminal": terminal,
    }


def test_default_lens_draws_only_impactful_open_alerts(client, admin_headers, db, dataset):
    ids = _scenario(db, dataset)

    response = _workspace(client, admin_headers, dataset.live_region.id, window="all")

    assert response.status_code == 200, response.text
    body = response.json()
    assert {item["id"] for item in body["impactful_alerts"]} == {
        str(ids["internal_impactful"].id),
        str(ids["official_impactful"].id),
        str(ids["future_impactful"].id),
    }
    assert body["window"] == "all"
    assert body["mode"] == "LIVE"
    assert body["region"]["code"] == "SAM-AMZ"


def test_hidden_counts_are_disjoint_and_cover_every_hidden_row(client, admin_headers, db, dataset):
    _scenario(db, dataset)

    body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()

    hidden = body["hidden"]
    assert hidden == {"advisory_count": 2, "context_count": 1, "unknown_count": 1}
    assert (
        hidden["advisory_count"]
        + hidden["context_count"]
        + hidden["unknown_count"]
        + len(body["impactful_alerts"])
        == 7
    )


def test_terminal_alerts_are_not_counted_or_drawn(client, admin_headers, db, dataset):
    ids = _scenario(db, dataset)

    body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    all_ids = {item["id"] for item in body["impactful_alerts"]}

    assert str(ids["terminal"].id) not in all_ids
    assert body["hidden"] == {
        "advisory_count": 2,
        "context_count": 1,
        "unknown_count": 1,
    }


def test_tier_all_reveals_advisory_context_and_unknown_rows(client, admin_headers, db, dataset):
    ids = _scenario(db, dataset)

    default_body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    all_body = _workspace(
        client, admin_headers, dataset.live_region.id, window="all", tier="ALL"
    ).json()

    revealed = {item["id"] for item in all_body["impactful_alerts"]}
    assert revealed == {
        str(ids["internal_impactful"].id),
        str(ids["internal_advisory"].id),
        str(ids["official_impactful"].id),
        str(ids["official_advisory"].id),
        str(ids["official_unmapped"].id),
        str(ids["official_overlay"].id),
        str(ids["future_impactful"].id),
    }
    # The hidden counters still report what the default lens would hide.
    assert all_body["hidden"] == default_body["hidden"]


def test_window_counts_are_cumulative_and_anchored_to_as_of(client, admin_headers, db, dataset):
    _scenario(db, dataset)

    body = _workspace(client, admin_headers, dataset.live_region.id, window="now").json()

    assert body["windows"] == {
        "active_now": 2,
        "next_24h": 2,
        "next_72h": 3,
        "all": 3,
    }
    # window=now draws only the two alerts valid now, not the +36h one.
    assert len(body["impactful_alerts"]) == 2


def test_expired_validity_is_not_in_the_now_window(client, admin_headers, db, dataset):
    expired_but_active = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        alert_type="Heavy Rain",
        provider="inmet",
        valid_from=NOW - timedelta(hours=48),
        valid_to=NOW - timedelta(hours=1),
    )
    db.commit()

    now_body = _workspace(client, admin_headers, dataset.live_region.id, window="now").json()
    all_body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()

    assert str(expired_but_active.id) not in {item["id"] for item in now_body["impactful_alerts"]}
    assert str(expired_but_active.id) in {item["id"] for item in all_body["impactful_alerts"]}


def test_lens_does_not_change_cases_or_priority_scores(client, admin_headers, db, dataset):
    _scenario(db, dataset)
    low = add_case(
        db,
        region=dataset.live_region,
        status=OpportunityStatus.IN_PROGRESS,
        priority_score=42.5,
    )
    high = add_case(
        db,
        region=dataset.live_region,
        status=OpportunityStatus.IN_TRANSPORT,
        priority_score=91.0,
    )
    db.commit()

    default_body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    all_body = _workspace(
        client, admin_headers, dataset.live_region.id, window="all", tier="ALL"
    ).json()

    def summary(body):
        return [(row["id"], row["priority_score"], row["outcome"]) for row in body["open_cases"]]

    assert summary(default_body) == summary(all_body)
    assert {row["id"] for row in default_body["open_cases"]} == {
        str(low.id),
        str(high.id),
    }
    assert [row["priority_score"] for row in default_body["open_cases"]] == [91.0, 42.5]


def test_lens_does_not_change_the_global_stock_block(client, admin_headers, db, dataset):
    _scenario(db, dataset)
    species = make_species(db, scientific_name="Tectona grandis")
    stock = add_stockpile(db, species=species, desired_m3=120)
    db.commit()

    default_body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    all_body = _workspace(
        client, admin_headers, dataset.live_region.id, window="all", tier="ALL"
    ).json()

    assert default_body["stock"] == all_body["stock"]
    row = next(item for item in default_body["stock"] if item["species"]["id"] == str(species.id))
    assert row["desired_m3"] == float(stock.desired_m3)
    # Region readers see species + desired only: no stock/gap quantity exists.
    assert set(row) == {"species", "desired_m3"}
    assert set(row["species"]) == {"id", "code", "scientific_name", "common_name"}


def test_empty_region_is_explicit_but_not_an_all_clear(client, admin_headers, dataset):
    response = _workspace(client, admin_headers, dataset.other_live_region.id, window="all")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["impactful_alerts"] == []
    assert body["open_cases"] == []
    assert body["stock"] == []
    assert body["hidden"] == {
        "advisory_count": 0,
        "context_count": 0,
        "unknown_count": 0,
    }
    assert body["windows"] == {
        "active_now": 0,
        "next_24h": 0,
        "next_72h": 0,
        "all": 0,
    }
    # Absence is explicit: no forecast row and unverified warning feeds are not
    # an all-clear (C-09).
    states = {entry["kind"]: entry["state"] for entry in body["freshness"]["providers"]}
    assert states["FORECAST"] == "NO_DATA"
    warning_states = {
        entry["state"] for entry in body["freshness"]["providers"] if entry["kind"] == "WARNINGS"
    }
    assert warning_states <= {"UNKNOWN", "STALE", "PARTIAL", "FAILED"}
    assert "OK" not in warning_states


def test_workspace_read_is_side_effect_free(client, admin_headers, db, dataset):
    _scenario(db, dataset)
    case = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    db.commit()

    def snapshot():
        return (
            db.scalar(select(func.count()).select_from(WeatherAlert)),
            db.scalar(
                select(AcquisitionOpportunity.priority_score).where(
                    AcquisitionOpportunity.id == case.id
                )
            ),
        )

    before = snapshot()
    _workspace(client, admin_headers, dataset.live_region.id, window="all")
    _workspace(client, admin_headers, dataset.live_region.id, window="all", tier="ALL")
    assert snapshot() == before


def test_freshness_carries_forecast_and_warning_providers(client, admin_headers, db, dataset):
    _scenario(db, dataset)

    body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()

    providers = body["freshness"]["providers"]
    kinds = {entry["kind"] for entry in providers}
    assert "FORECAST" in kinds
    assert "WARNINGS" in kinds
    forecast = next(entry for entry in providers if entry["kind"] == "FORECAST")
    assert forecast["provider"] == "open-meteo"
    assert forecast["state"] in {"OK", "STALE", "NO_DATA"}
    assert all(entry["stale_after_minutes"] >= 1 for entry in providers)


def test_replay_workspace_never_mixes_live_rows(client, admin_headers, db, dataset):
    _scenario(db, dataset)
    replay_threshold = make_threshold(
        db,
        dataset.replay_region,
        mode=Mode.REPLAY,
        rule_id="SAM-REPLAY",
        hazard_class="FLOOD",
        impact_tier="IMPACTFUL",
    )
    replay_alert = add_internal_alert(
        db,
        region=dataset.replay_region,
        point=dataset.replay_point,
        run=dataset.replay_run,
        threshold=replay_threshold,
        valid_from=NOW - timedelta(hours=1),
        valid_to=NOW + timedelta(hours=1),
    )
    db.commit()

    replay_body = client.get(
        f"{API}/regions/{dataset.replay_region.id}/workspace",
        headers=admin_headers,
        params={"mode": "REPLAY", **WINDOW},
    ).json()

    assert [row["id"] for row in replay_body["impactful_alerts"]] == [str(replay_alert.id)]
    assert replay_body["mode"] == "REPLAY"


# ---------------------------------------------------------------------------
# Awaiting-approval count (D-85, T1-63)
# ---------------------------------------------------------------------------


def test_awaiting_approval_counts_pending_latest_reviews(client, admin_headers, db, dataset):
    pending = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=pending, decision="PENDING")
    blocked = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=blocked, decision="BLOCKED")
    passed = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=passed, decision="PASSED")
    add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    db.commit()

    body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()

    assert "awaiting_approval" in body
    assert body["awaiting_approval"] == 1
    # The count is the latest-review group subset of the same open-case rows.
    assert len(body["open_cases"]) == 4


def test_in_transport_and_closed_are_not_awaiting_approval(client, admin_headers, db, dataset):
    add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_TRANSPORT)
    closed = add_case(db, region=dataset.live_region, status=OpportunityStatus.CLOSED)
    add_review(db, case=closed, decision="PENDING")
    db.commit()

    body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()

    assert [row["status"] for row in body["open_cases"]] == ["IN_TRANSPORT"]
    # A real zero, never null/missing (C-09).
    assert body["awaiting_approval"] == 0
    assert body["awaiting_approval"] is not None

    empty = _workspace(client, admin_headers, dataset.other_live_region.id, window="all").json()
    assert empty["open_cases"] == []
    assert empty["awaiting_approval"] == 0


def test_awaiting_approval_is_mode_scoped(client, admin_headers, db, dataset):
    live = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=live, decision="PENDING")
    replay_one = add_case(db, region=dataset.replay_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=replay_one, decision="PENDING")
    replay_two = add_case(db, region=dataset.replay_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=replay_two, decision="PENDING")
    db.commit()

    live_body = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    replay_body = client.get(
        f"{API}/regions/{dataset.replay_region.id}/workspace",
        headers=admin_headers,
        params={"mode": "REPLAY", **WINDOW},
    ).json()

    # The REPLAY rows never leak into the LIVE count and vice versa.
    assert live_body["awaiting_approval"] == 1
    assert replay_body["awaiting_approval"] == 2


def test_awaiting_approval_matches_overview_kpi_for_the_same_region(
    client, admin_headers, db, dataset
):
    first = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=first, decision="PENDING")
    second = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=second, decision="PENDING")
    # Another in-scope region must not leak into the narrowed report.
    other = add_case(
        db,
        region=dataset.other_live_region,
        status=OpportunityStatus.IN_PROGRESS,
    )
    add_review(db, case=other, decision="PENDING")
    db.commit()

    workspace = _workspace(client, admin_headers, dataset.live_region.id, window="all").json()
    overview = client.get(
        f"{API}/overview/overview",
        headers=admin_headers,
        params={"region_id": str(dataset.live_region.id), "as_of": NOW.isoformat()},
    )
    assert overview.status_code == 200, overview.text

    assert workspace["awaiting_approval"] == 2
    assert overview.json()["kpis"]["awaiting_approval"] == workspace["awaiting_approval"]


def test_awaiting_approval_is_not_time_filtered(client, admin_headers, db, dataset):
    """The acquisition window filters alerts only, never the case count."""

    first = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=first, decision="PENDING")
    second = add_case(db, region=dataset.live_region, status=OpportunityStatus.IN_PROGRESS)
    add_review(db, case=second, decision="PENDING")
    db.commit()

    counts = {
        window: _workspace(client, admin_headers, dataset.live_region.id, window=window).json()[
            "awaiting_approval"
        ]
        for window in ("now", "next_24h", "all")
    }

    assert counts == {"now": 2, "next_24h": 2, "all": 2}


# ---------------------------------------------------------------------------
# Authorization and validation
# ---------------------------------------------------------------------------


def test_missing_token_is_401(client, dataset):
    response = _workspace(client, None, dataset.live_region.id)

    assert response.status_code == 401


def test_out_of_scope_region_is_403(client, scoped_headers, dataset):
    response = _workspace(client, scoped_headers, dataset.other_live_region.id)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_unknown_region_is_404(client, admin_headers):
    response = _workspace(client, admin_headers, uuid.uuid4())

    assert response.status_code == 404


def test_unknown_mode_region_pair_is_404(client, admin_headers, dataset):
    response = client.get(
        f"{API}/regions/{dataset.live_region.id}/workspace",
        headers=admin_headers,
        params={"mode": "REPLAY", **WINDOW},
    )

    assert response.status_code == 404


def test_naive_as_of_is_422(client, admin_headers, dataset):
    response = client.get(
        f"{API}/regions/{dataset.live_region.id}/workspace",
        headers=admin_headers,
        params={"as_of": "2026-12-01T12:00:00"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "params",
    [
        {"window": "yesterday"},
        {"tier": "ADVISORY"},
    ],
)
def test_invalid_lens_parameters_are_422(client, admin_headers, dataset, params):
    response = client.get(
        f"{API}/regions/{dataset.live_region.id}/workspace",
        headers=admin_headers,
        params={**WINDOW, **params},
    )

    assert response.status_code == 422


def test_as_of_defaults_for_live_mode(client, admin_headers, dataset):
    response = client.get(
        f"{API}/regions/{dataset.live_region.id}/workspace",
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    assert datetime.fromisoformat(response.json()["as_of"]).tzinfo is not None
