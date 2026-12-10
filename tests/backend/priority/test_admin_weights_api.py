"""``GET``/``PUT /admin/priority-weights``: RBAC, validation, audit (ADR-0014 §3)."""

from __future__ import annotations

from priority_support import API, auth_headers, make_user, seed_weights
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system import AuditLog

PATH = f"{API}/admin/priority-weights"


def _body(**overrides) -> dict:
    weights = {
        "severity": 0.4,
        "urgency": 0.3,
        "stock_gap": 0.2,
        "freshness": 0.1,
    }
    weights.update(overrides.pop("weights", {}))
    payload: dict = {"weights": weights}
    payload.update(overrides)
    return payload


def _admin(session: Session):
    user = make_user(session, roles=["admin"], region_ids=["*"])
    session.commit()
    return user


def _manager(session: Session):
    user = make_user(session, roles=["manager"], region_ids=["*"])
    session.commit()
    return user


def _specialist(session: Session):
    user = make_user(session, roles=["specialist"], region_ids=["*"])
    session.commit()
    return user


def _audits(session: Session) -> list[AuditLog]:
    return list(
        session.scalars(select(AuditLog).where(AuditLog.action == "priority_weights.created"))
    )


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


def test_get_and_put_are_admin_only(client, db_session: Session) -> None:
    assert client.get(PATH).status_code == 401

    manager = _manager(db_session)
    assert client.get(PATH, headers=auth_headers(manager)).status_code == 403
    assert client.put(PATH, json=_body(), headers=auth_headers(manager)).status_code == 403

    specialist = _specialist(db_session)
    assert client.get(PATH, headers=auth_headers(specialist)).status_code == 403
    assert client.put(PATH, json=_body(), headers=auth_headers(specialist)).status_code == 403


# ---------------------------------------------------------------------------
# GET state and append behaviour
# ---------------------------------------------------------------------------


def test_get_without_rows_reports_default_constant(client, db_session: Session) -> None:
    admin = _admin(db_session)

    response = client.get(PATH, headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "LIVE"
    assert body["active"] is None
    assert body["versions"] == []
    assert body["default_weights"] == {
        "severity": 0.3,
        "urgency": 0.25,
        "stock_gap": 0.25,
        "freshness": 0.2,
        "sum": 1.0,
    }


def test_put_appends_version_and_audits_once(client, db_session: Session) -> None:
    admin = _admin(db_session)
    seed_weights(db_session)
    db_session.commit()

    response = client.put(PATH, json=_body(note="Q3 weighting"), headers=auth_headers(admin))
    assert response.status_code == 201, response.text
    version = response.json()
    assert version["version"] == 2
    assert version["mode"] == "LIVE"
    assert version["weights"]["severity"] == 0.4
    assert version["weights"]["sum"] == 1.0
    assert version["note"] == "Q3 weighting"
    assert version["created_by"] == str(admin.id)
    assert version["active"] is True

    state = client.get(PATH, headers=auth_headers(admin)).json()
    assert state["active"]["version"] == 2
    assert [row["version"] for row in state["versions"]] == [2, 1]
    assert state["versions"][0]["active"] is True
    assert state["versions"][1]["active"] is False

    audits = _audits(db_session)
    assert len(audits) == 1
    assert audits[0].actor_type.value == "USER"
    assert audits[0].actor_id == admin.id
    assert audits[0].mode.value == "LIVE"
    assert audits[0].after["version"] == 2
    assert audits[0].after["weights"]["severity"] == 0.4
    assert audits[0].before["weights_version"] == 1


def test_future_effective_from_leaves_the_current_version_active(
    client, db_session: Session
) -> None:
    admin = _admin(db_session)
    seed_weights(db_session)
    db_session.commit()

    response = client.put(
        PATH,
        json=_body(effective_from="2027-01-01T00:00:00Z"),
        headers=auth_headers(admin),
    )
    assert response.status_code == 201, response.text
    assert response.json()["active"] is False

    state = client.get(PATH, headers=auth_headers(admin)).json()
    assert state["active"]["version"] == 1

    # The audit ``before`` is the *active* row (v1), not the future-dated v2.
    audits = _audits(db_session)
    assert len(audits) == 1
    assert audits[0].before["weights_version"] == 1
    assert audits[0].before["weights"]["severity"] == 0.3
    assert audits[0].after["version"] == 2
    assert audits[0].after["effective_from"].startswith("2027-01-01")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_sum_outside_tolerance_has_the_documented_code(client, db_session: Session) -> None:
    admin = _admin(db_session)
    response = client.put(
        PATH,
        json=_body(
            weights={
                "severity": 0.5,
                "urgency": 0.3,
                "stock_gap": 0.2,
                "freshness": 0.2,
            }
        ),
        headers=auth_headers(admin),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "WEIGHTS_SUM_OUT_OF_TOLERANCE"
    assert _audits(db_session) == []


def test_weight_range_and_precision_are_rejected(client, db_session: Session) -> None:
    admin = _admin(db_session)
    headers = auth_headers(admin)

    too_large = client.put(
        PATH,
        json=_body(
            weights={
                "severity": 1.2,
                "urgency": 0.0,
                "stock_gap": 0.0,
                "freshness": 0.0,
            }
        ),
        headers=headers,
    )
    assert too_large.status_code == 422

    negative = client.put(
        PATH,
        json=_body(
            weights={
                "severity": -0.1,
                "urgency": 0.4,
                "stock_gap": 0.4,
                "freshness": 0.3,
            }
        ),
        headers=headers,
    )
    assert negative.status_code == 422

    too_precise = client.put(
        PATH,
        json=_body(
            weights={
                "severity": 0.3001,
                "urgency": 0.2999,
                "stock_gap": 0.2,
                "freshness": 0.2,
            }
        ),
        headers=headers,
    )
    assert too_precise.status_code == 422


def test_unknown_field_and_long_note_are_rejected(client, db_session: Session) -> None:
    admin = _admin(db_session)
    headers = auth_headers(admin)

    unknown = client.put(PATH, json=_body(bogus=1), headers=headers)
    assert unknown.status_code == 422

    long_note = client.put(PATH, json=_body(note="x" * 501), headers=headers)
    assert long_note.status_code == 422
    assert _audits(db_session) == []


# ---------------------------------------------------------------------------
# 409 paths
# ---------------------------------------------------------------------------


def test_replay_mutation_is_immutable(client, db_session: Session) -> None:
    admin = _admin(db_session)
    response = client.put(f"{PATH}?mode=REPLAY", json=_body(), headers=auth_headers(admin))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "REPLAY_CONFIG_IMMUTABLE"
    assert _audits(db_session) == []


def test_effective_from_must_not_precede_the_latest_version(client, db_session: Session) -> None:
    admin = _admin(db_session)
    seed_weights(db_session)
    db_session.commit()

    response = client.put(
        PATH,
        json=_body(effective_from="2025-12-31T23:59:59Z"),
        headers=auth_headers(admin),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "EFFECTIVE_FROM_NOT_MONOTONIC"

    # Equal to the latest effective_from is allowed (not "preceding").
    allowed = client.put(
        PATH,
        json=_body(effective_from="2026-01-01T00:00:00Z"),
        headers=auth_headers(admin),
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["version"] == 2


def test_seeded_rows_are_not_mutated_by_put(client, db_session: Session) -> None:
    admin = _admin(db_session)
    seed_weights(db_session)
    db_session.commit()

    before_state = client.get(PATH, headers=auth_headers(admin)).json()
    assert before_state["versions"][0]["version"] == 1

    client.put(PATH, json=_body(), headers=auth_headers(admin))

    state = client.get(PATH, headers=auth_headers(admin)).json()
    seed_row = next(row for row in state["versions"] if row["version"] == 1)
    assert seed_row["weights"] == before_state["versions"][0]["weights"]
    assert seed_row["created_by"] is None
