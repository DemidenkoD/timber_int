"""Effective priority-weight resolution (ADR-0014 §3.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from priority_support import insert_weights
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.priority.weights import DEFAULT_WEIGHTS, resolve_weights


def test_no_rows_uses_the_bootstrap_constant(db_session: Session) -> None:
    weights = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 6, 1, tzinfo=UTC))
    assert weights.version == 0
    assert weights.source == "DEFAULT_CONSTANT"
    assert weights == DEFAULT_WEIGHTS
    assert weights.sum == 1


def test_highest_version_at_or_before_as_of_wins(db_session: Session) -> None:
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=1,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
    )
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=2,
        severity="0.400",
        urgency="0.300",
        stock_gap="0.200",
        freshness="0.100",
        effective_from=datetime(2026, 3, 1, tzinfo=UTC),
    )
    db_session.commit()

    early = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 2, 1, tzinfo=UTC))
    assert early.version == 1

    late = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 4, 1, tzinfo=UTC))
    assert late.version == 2
    assert late.severity == Decimal("0.400")
    assert late.source == "TABLE"


def test_highest_version_wins_even_with_an_earlier_effective_from(
    db_session: Session,
) -> None:
    # Selection is by highest version with effective_from <= as_of, not by the
    # latest effective_from.
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=1,
        severity="0.200",
        urgency="0.300",
        stock_gap="0.300",
        freshness="0.200",
        effective_from=datetime(2026, 3, 1, tzinfo=UTC),
    )
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=2,
        severity="0.400",
        urgency="0.300",
        stock_gap="0.200",
        freshness="0.100",
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db_session.commit()

    weights = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 6, 1, tzinfo=UTC))
    assert weights.version == 2
    assert weights.severity == Decimal("0.400")

    before_v1_became_effective = resolve_weights(
        db_session, mode=Mode.LIVE, as_of=datetime(2026, 2, 1, tzinfo=UTC)
    )
    assert before_v1_became_effective.version == 2


def test_a_future_version_is_not_effective_yet(db_session: Session) -> None:
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=1,
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
    )
    insert_weights(
        db_session,
        mode=Mode.LIVE,
        version=2,
        severity="0.400",
        urgency="0.300",
        stock_gap="0.200",
        freshness="0.100",
        effective_from=datetime(2027, 1, 1, tzinfo=UTC),
    )
    db_session.commit()

    weights = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 6, 1, tzinfo=UTC))
    assert weights.version == 1


def test_modes_are_independent(db_session: Session) -> None:
    insert_weights(
        db_session,
        mode=Mode.REPLAY,
        version=4,
        severity="0.400",
        urgency="0.300",
        stock_gap="0.200",
        freshness="0.100",
        effective_from=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db_session.commit()

    live = resolve_weights(db_session, mode=Mode.LIVE, as_of=datetime(2026, 6, 1, tzinfo=UTC))
    replay = resolve_weights(db_session, mode=Mode.REPLAY, as_of=datetime(2026, 6, 1, tzinfo=UTC))
    assert live.version == 0
    assert replay.version == 4
