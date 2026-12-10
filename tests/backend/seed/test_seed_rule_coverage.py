"""Explicit D-61 rule classification and per-region IMPACTFUL coverage (T1-36)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Region, RuleThreshold
from app.models.enums import HazardClass, ImpactTier, Mode
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

REGION_CODES = {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}
RULES_FIXTURE = (
    Path(__file__).resolve().parents[3] / "src" / "fixtures" / "rules" / "thresholds.json"
)


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_fixture_states_hazard_and_tier_explicitly_for_every_rule() -> None:
    payload = json.loads(RULES_FIXTURE.read_text(encoding="utf-8"))
    records = payload["records"]
    assert len(records) == 9

    for raw in records:
        assert "hazard_class" in raw, raw["rule_id"]
        assert "impact_tier" in raw, raw["rule_id"]
        assert raw["hazard_class"] in {item.value for item in HazardClass}
        assert raw["impact_tier"] in {item.value for item in ImpactTier}


def test_every_region_has_an_enabled_impactful_live_rule(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(
                Region.code,
                RuleThreshold.rule_id,
                RuleThreshold.hazard_class,
                RuleThreshold.impact_tier,
            )
            .select_from(RuleThreshold)
            .join(Region, RuleThreshold.region_id == Region.id)
            .where(
                Region.mode == Mode.LIVE,
                RuleThreshold.mode == Mode.LIVE,
                RuleThreshold.enabled.is_(True),
            )
        ).all()

    impactful = {code for code, _rule, _hazard, tier in rows if tier is ImpactTier.IMPACTFUL}
    assert impactful == REGION_CODES

    # The two new regions carry the expected classification, not the model
    # default (OTHER/ADVISORY).
    by_rule = {rule: hazard for _code, rule, hazard, _tier in rows}
    assert by_rule["IND-RAIN-01"] is HazardClass.PRECIP
    assert by_rule["CHN-STORM-01"] is HazardClass.STORM

    # The pre-0007 GULF-GUST-01 intent is preserved: a trigger rule that starts
    # IMPACTFUL, WIND, with its 63.0 km/h tropical-storm-force note intact.
    gulf = [row for row in rows if row.rule_id == "GULF-GUST-01"]
    assert len(gulf) == 1
    _code, _rule, hazard, tier = gulf[0]
    assert hazard is HazardClass.WIND
    assert tier is ImpactTier.IMPACTFUL
    with session_factory() as session:
        note = session.scalar(
            select(RuleThreshold.note).where(
                RuleThreshold.mode == Mode.LIVE,
                RuleThreshold.rule_id == "GULF-GUST-01",
            )
        )
    assert note and "34 kn" in note and "tropical-storm-force" in note.lower()
