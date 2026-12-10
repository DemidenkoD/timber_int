"""Database CHECK constraints for D-39/D-40 (raw-SQL negative paths)."""

from __future__ import annotations

import itertools
import uuid

import pytest
import sqlalchemy as sa
from correlation_support import NOW, make_region, make_user
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

_REF_COUNTER = itertools.count(1)

_INSERT = sa.text(
    "INSERT INTO acquisition_opportunities"
    " (id, case_key, reference, title, region_id,"
    "  human_severity_override, human_severity_override_raw,"
    "  severity_override_reason, severity_override_by, severity_override_at,"
    "  acquired_volume_m3, effort_hours)"
    " VALUES (:id, :case_key, :reference, 'Constraint case', :region_id,"
    "  :human_severity_override, :human_severity_override_raw,"
    "  :severity_override_reason, :severity_override_by, :severity_override_at,"
    "  :acquired_volume_m3, :effort_hours)"
)


@pytest.fixture()
def context(db_session: Session):
    region = make_region(db_session, "SAM-AMZ")
    user = make_user(db_session, roles=["manager"], region_ids=[region.id])
    db_session.commit()
    return region, user


def _row(region, user) -> dict:
    return {
        "id": uuid.uuid4(),
        "case_key": f"CONSTRAINT-{uuid.uuid4().hex}",
        "reference": f"TST-MAH-{next(_REF_COUNTER):04d}",
        "region_id": region.id,
        "human_severity_override": None,
        "human_severity_override_raw": None,
        "severity_override_reason": None,
        "severity_override_by": None,
        "severity_override_at": None,
        "acquired_volume_m3": None,
        "effort_hours": None,
    }


def _insert(engine: Engine, **overrides) -> None:
    with engine.begin() as connection:
        connection.execute(_INSERT, overrides)


def _valid_override(region, user, **overrides) -> dict:
    row = _row(region, user)
    row.update(
        {
            "human_severity_override": "HIGH",
            "human_severity_override_raw": "Orange",
            "severity_override_reason": "Operator triaged the warning as HIGH",
            "severity_override_by": user.id,
            "severity_override_at": NOW,
        }
    )
    row.update(overrides)
    return row


def _valid_metrics(region, user, **overrides) -> dict:
    row = _row(region, user)
    row.update({"acquired_volume_m3": 12.5, "effort_hours": 48.0})
    row.update(overrides)
    return row


def test_complete_override_and_metrics_are_accepted(engine: Engine, context) -> None:
    region, user = context
    _insert(engine, **_valid_override(region, user))
    _insert(engine, **_valid_metrics(region, user))


def test_level_without_reason_actor_or_timestamp_is_rejected(engine: Engine, context) -> None:
    region, user = context
    with pytest.raises(IntegrityError):
        _insert(
            engine,
            **_valid_override(region, user, severity_override_reason=None),
        )
    with pytest.raises(IntegrityError):
        _insert(
            engine,
            **_valid_override(region, user, severity_override_by=None),
        )
    with pytest.raises(IntegrityError):
        _insert(
            engine,
            **_valid_override(region, user, severity_override_at=None),
        )


def test_blank_reason_is_rejected(engine: Engine, context) -> None:
    region, user = context
    with pytest.raises(IntegrityError):
        _insert(engine, **_valid_override(region, user, severity_override_reason="   "))


def test_raw_label_alone_is_rejected(engine: Engine, context) -> None:
    region, user = context
    with pytest.raises(IntegrityError):
        _insert(
            engine,
            **_row(region, user) | {"human_severity_override_raw": "Severe"},
        )


def test_invalid_level_value_is_rejected(engine: Engine, context) -> None:
    region, user = context
    with pytest.raises(IntegrityError):
        _insert(
            engine,
            **_valid_override(region, user, human_severity_override="SEVERE"),
        )


def test_negative_metrics_are_rejected(engine: Engine, context) -> None:
    region, user = context
    with pytest.raises(IntegrityError):
        _insert(engine, **_valid_metrics(region, user, acquired_volume_m3=-0.001))
    with pytest.raises(IntegrityError):
        _insert(engine, **_valid_metrics(region, user, effort_hours=-1))
