"""Idempotent load, deterministic ids, mode isolation and scoped reset (T1-03)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    Contractor,
    ContractorCapability,
    ContractorRegion,
    MonitoringPoint,
    Region,
    RegulatoryRestriction,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.enums import ApprovalStatus, Mode, RegionLevel
from app.seed.__main__ import build_parser
from app.seed.dataset import SeedDataError, load_dataset
from app.seed.ids import SEED_NAMESPACE, region_seed_id, seed_id
from app.seed.loader import SeedResult, load_seed, reset_seed

pytestmark = pytest.mark.db

MODELS: dict[str, Any] = {
    "regions": Region,
    "monitoring_points": MonitoringPoint,
    "timber_species": TimberSpecies,
    "species_distributions": SpeciesDistribution,
    "regulatory_restrictions": RegulatoryRestriction,
    "contractors": Contractor,
    "contractor_regions": ContractorRegion,
    "contractor_capabilities": ContractorCapability,
}

MODE_MODELS = (Region, Contractor)


def _count(session: Session, model: Any, *criteria: Any) -> int:
    statement = select(func.count()).select_from(model).where(*criteria)
    return session.scalar(statement) or 0


def _snapshot(session: Session) -> dict[str, list[str]]:
    return {
        key: sorted(str(entity_id) for entity_id in session.scalars(select(model.id)))
        for key, model in MODELS.items()
    }


def _assert_counts(session: Session, expected: dict[str, int]) -> None:
    actual = {key: _count(session, model) for key, model in MODELS.items()}
    assert actual == expected


def test_load_is_idempotent_and_counts_are_exact(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
    expected_counts: dict[str, int],
) -> None:
    with session_factory() as session:
        first = load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        before = _snapshot(session)
        second = load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        after = _snapshot(session)

    assert first.counts == expected_counts
    assert second.counts == expected_counts
    assert first.total == second.total == sum(expected_counts.values())
    assert before == after

    with session_factory() as session:
        _assert_counts(session, expected_counts)


def test_ids_are_stable_live_uuid5_values(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

        region = session.scalar(select(Region).where(Region.code == "SAM-AMZ"))
        assert region is not None
        assert region.mode == Mode.LIVE
        assert region.id == region_seed_id("SAM-AMZ")
        assert region.id == uuid.uuid5(SEED_NAMESPACE, "LIVE:region:SAM-AMZ")

        for model in MODE_MODELS:
            assert _count(session, model, model.mode != Mode.LIVE) == 0
            assert _count(session, model, model.mode == Mode.REPLAY) == 0


def test_reset_removes_only_deterministically_seeded_live_rows(
    session_factory: sessionmaker[Session],
    seed_fixtures_dir,
    expected_reset_counts: dict[str, int],
) -> None:
    unrelated_region_id = uuid.uuid4()
    unrelated_contractor_id = uuid.uuid4()

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.add(
            Region(
                id=unrelated_region_id,
                mode=Mode.LIVE,
                code="ZZZ-UNRELATED",
                name="Unrelated Test Region",
                level=RegionLevel.REGION,
                geometry=WKTElement("MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)))", srid=4326),
                timezone="UTC",
                active=True,
            )
        )
        session.add(
            Contractor(
                id=unrelated_contractor_id,
                mode=Mode.LIVE,
                name="Unrelated Test Contractor",
                legal_name="Unrelated Test Contractor (fictional)",
                country="Testland",
                languages=["en"],
                approval_status=ApprovalStatus.REJECTED,
                qualifications=[],
                cooperation_history={"note": "unrelated test row"},
                notes="Must survive seed reset.",
                fictional=True,
            )
        )
        session.commit()

    with session_factory() as session:
        result = reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    assert result.counts == expected_reset_counts
    assert result.total == sum(expected_reset_counts.values())

    with session_factory() as session:
        assert _count(session, Region) == 1
        assert _count(session, Contractor) == 1
        assert session.get(Region, unrelated_region_id) is not None
        assert session.get(Contractor, unrelated_contractor_id) is not None
        for key, model in MODELS.items():
            if key in {"regions", "contractors"}:
                continue
            assert _count(session, model) == 0, key

    with session_factory() as session:
        second = reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        assert second.counts == dict.fromkeys(expected_reset_counts, 0)


def test_reset_then_load_restores_identical_ids(
    session_factory: sessionmaker[Session], seed_fixtures_dir
) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        before = _snapshot(session)

    with session_factory() as session:
        reset_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()
        assert _snapshot(session) == before


def test_dataset_rejects_unknown_references(
    tmp_path, seed_fixtures_dir, session_factory: sessionmaker[Session]
) -> None:
    """A broken fixture must fail before any row is written."""

    fixture_root = tmp_path / "seed"
    fixture_root.mkdir()
    for path in seed_fixtures_dir.glob("*.json"):
        fixture_root.joinpath(path.name).write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8"
        )

    distributions_path = fixture_root / "species_distributions.json"
    payload = json.loads(distributions_path.read_text(encoding="utf-8"))
    payload["records"][0]["region_code"] = "ATL-EU"
    distributions_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SeedDataError, match="unknown region"):
        load_dataset(fixture_root)

    with session_factory() as session:
        assert _count(session, Region) == 0


def test_fixture_mode_and_manifest_are_live(seed_fixtures_dir) -> None:
    dataset = load_dataset(seed_fixtures_dir)
    assert dataset.counts == {
        "regions": 5,
        "monitoring_points": 30,
        "timber_species": 30,
        "species_distributions": 38,
        "regulatory_restrictions": 16,
        "contractors": 15,
        "contractor_regions": 15,
        "contractor_capabilities": 31,
    }
    assert seed_id("region", "SAM-AMZ") == region_seed_id("SAM-AMZ")


def test_loader_accepts_explicit_fixture_directory(
    seed_fixtures_dir,
    seed_loader: Callable[[], SeedResult],
    expected_counts: dict[str, int],
) -> None:
    result = seed_loader()
    assert result.action == "load"
    assert result.mode == Mode.LIVE
    assert result.total == sum(expected_counts.values())
    assert (seed_fixtures_dir / "manifest.json").is_file()


def test_cli_supports_load_and_reset_flags() -> None:
    parser = build_parser()
    assert parser.parse_args([]).action == "load"
    assert parser.parse_args(["load"]).action == "load"
    assert parser.parse_args(["reset"]).action == "reset"
    assert parser.parse_args(["load", "--reset"]).reset is True
    assert parser.parse_args(["load", "--fixtures-dir", "/tmp/seed"]).fixtures_dir == "/tmp/seed"
