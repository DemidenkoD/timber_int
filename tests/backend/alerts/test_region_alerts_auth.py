"""Authentication, region scope and unknown-region handling for the alerts read."""

from __future__ import annotations

import uuid

from alerts_support import API, NOW, add_internal_alert


def _get(client, headers, region_id, params=None):
    return client.get(f"{API}/regions/{region_id}/alerts", headers=headers, params=params)


def test_missing_token_is_401(client, dataset):
    response = _get(client, None, dataset.live_region.id)

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_in_scope_specialist_can_read(client, scoped_headers, db, dataset):
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, scoped_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    assert response.json()["count"] == 1


def test_out_of_scope_region_is_403(client, scoped_headers, dataset):
    response = _get(client, scoped_headers, dataset.other_live_region.id)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_unknown_region_is_404(client, admin_headers):
    response = _get(client, admin_headers, uuid.uuid4())

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_region_of_the_other_mode_is_404(client, admin_headers, dataset):
    response = _get(
        client,
        admin_headers,
        dataset.live_region.id,
        {"mode": "REPLAY"},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_authenticated_user_without_a_matrix_role_is_denied(client, make_user, login, db, dataset):
    user = make_user(username="norole", roles=("specialist",))
    user.roles = []
    db.commit()

    response = _get(client, login("norole"), dataset.live_region.id)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
