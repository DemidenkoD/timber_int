"""Approved + SALVAGE + restricted-material contractor coverage per region (T1-36)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Contractor, ContractorCapability, ContractorRegion, Region
from app.models.enums import ApprovalStatus, Mode
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

REGION_CODES = {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}


@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_every_region_has_an_approved_salvage_restricted_contractor(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(Contractor, Region.code)
            .select_from(Contractor)
            .join(ContractorRegion, ContractorRegion.contractor_id == Contractor.id)
            .join(Region, ContractorRegion.region_id == Region.id)
            .where(
                Contractor.mode == Mode.LIVE,
                Region.mode == Mode.LIVE,
                Contractor.approval_status == ApprovalStatus.APPROVED,
            )
        ).all()

        salvage_ids = set(
            session.scalars(
                select(ContractorCapability.contractor_id).where(
                    ContractorCapability.capability == "SALVAGE"
                )
            ).all()
        )

    qualified: dict[str, list[str]] = {code: [] for code in REGION_CODES}
    for contractor, code in rows:
        has_restricted = any(
            isinstance(item, dict) and item.get("type") == "RESTRICTED_MATERIAL"
            for item in (contractor.qualifications or [])
        )
        if contractor.id in salvage_ids and has_restricted:
            qualified[code].append(contractor.name)
            for item in contractor.qualifications:
                if item.get("type") == "RESTRICTED_MATERIAL":
                    assert item["verified"] is True
                    assert item["evidence_ref"].startswith("FICTIONAL-")

    assert set(qualified) == REGION_CODES
    assert all(names for names in qualified.values()), qualified
