"""Fictional contractors and procurement demand seed rows (T1-03, P1-08/P1-09)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    Contractor,
    ContractorCapability,
    ContractorRegion,
    Region,
)
from app.models.enums import (
    ApprovalStatus,
    CoverageLevel,
    Mode,
)
from app.seed.loader import load_seed

pytestmark = pytest.mark.db

EXPECTED_CONTRACTORS = {
    "VerdeOrigen Ltda": {
        "country": "Brazil",
        "languages": ["pt-BR"],
        "status": "APPROVED",
        "region": "SAM-AMZ",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "TRANSPORT", "MILLING"},
        "restricted": True,
    },
    "Andes Timber Collective": {
        "country": "Peru",
        "languages": ["es-PE"],
        "status": "APPROVED",
        "region": "SAM-AMZ",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "STORAGE"},
        "restricted": False,
    },
    "Selva Legal S.A.S.": {
        "country": "Colombia",
        "languages": ["es-CO"],
        "status": "PENDING",
        "region": "SAM-AMZ",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "EXPORT_DOCS"},
        "restricted": False,
    },
    "Maderas del Golfo": {
        "country": "Mexico",
        "languages": ["es-MX"],
        "status": "APPROVED",
        "region": "LAT-GULF",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "TRANSPORT"},
        "restricted": False,
    },
    "Belize Hardwood Partners": {
        "country": "Belize",
        "languages": ["en-BZ"],
        "status": "APPROVED",
        "region": "LAT-GULF",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "MILLING", "EXPORT_DOCS"},
        "restricted": True,
    },
    "Cedro Maya S.A.": {
        "country": "Guatemala",
        "languages": ["es-GT"],
        "status": "APPROVED",
        "region": "LAT-GULF",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "STORAGE"},
        "restricted": False,
    },
    "Western Ghats Woodworks": {
        "country": "India",
        "languages": ["en-IN"],
        "status": "APPROVED",
        "region": "IND-WGH",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "MILLING"},
        "restricted": True,
    },
    "Malabar Salvage Co.": {
        "country": "India",
        "languages": ["ml-IN", "en-IN"],
        "status": "APPROVED",
        "region": "IND-WGH",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "TRANSPORT"},
        "restricted": False,
    },
    "Deccan Timber Associates": {
        "country": "India",
        "languages": ["hi-IN", "en-IN"],
        "status": "SUSPENDED",
        "region": "IND-WGH",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE"},
        "restricted": False,
    },
    "Yunnan Fine Woods": {
        "country": "China",
        "languages": ["zh-CN"],
        "status": "APPROVED",
        "region": "CHN-YUN",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "MILLING"},
        "restricted": True,
    },
    "Guangxi Hardwood Guild": {
        "country": "China",
        "languages": ["zh-CN"],
        "status": "APPROVED",
        "region": "CHN-YUN",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "STORAGE"},
        "restricted": False,
    },
    "Pearl River Reclaimed Timber": {
        "country": "China",
        "languages": ["zh-CN", "en"],
        "status": "PENDING",
        "region": "CHN-YUN",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE"},
        "restricted": False,
    },
    "Nusantara Salvage": {
        "country": "Indonesia",
        "languages": ["id-ID"],
        "status": "APPROVED",
        "region": "SEA-ISL",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "TRANSPORT"},
        "restricted": False,
    },
    "Malaya Timber Recovery": {
        "country": "Malaysia",
        "languages": ["ms-MY", "en"],
        "status": "APPROVED",
        "region": "SEA-ISL",
        "coverage": "PRIMARY",
        "capabilities": {"SALVAGE", "MILLING", "EXPORT_DOCS"},
        "restricted": True,
    },
    "Mekong Wood Collective": {
        "country": "Thailand / Vietnam",
        "languages": ["th-TH", "vi-VN", "en"],
        "status": "APPROVED",
        "region": "SEA-ISL",
        "coverage": "SECONDARY",
        "capabilities": {"SALVAGE", "STORAGE"},
        "restricted": False,
    },
}


# Ledger key: (species, scope, region). Two species appear twice because one
# SAM-AMZ regional row gained a second quarter and one species has a GLOBAL row.
@pytest.fixture()
def loaded(session_factory: sessionmaker[Session], seed_fixtures_dir) -> None:
    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()


def test_contractors_are_fictional_complete_and_three_per_region(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        rows = session.execute(
            select(Contractor, Region.code, ContractorRegion.coverage_level)
            .select_from(Contractor)
            .join(ContractorRegion, ContractorRegion.contractor_id == Contractor.id)
            .join(Region, ContractorRegion.region_id == Region.id)
        ).all()
        assert len(rows) == 15
        assert {contractor.name for contractor, _code, _coverage in rows} == set(
            EXPECTED_CONTRACTORS
        )

        capability_rows: dict[str, set[str]] = {}
        for contractor_id, capability, verified, verified_at, evidence_ref in session.execute(
            select(
                ContractorCapability.contractor_id,
                ContractorCapability.capability,
                ContractorCapability.verified,
                ContractorCapability.verified_at,
                ContractorCapability.evidence_ref,
            )
        ):
            assert verified is True
            assert verified_at is not None
            assert evidence_ref and evidence_ref.startswith("FICTIONAL-")
            capability_rows.setdefault(str(contractor_id), set()).add(capability)

        for contractor, region_code, coverage in rows:
            expected = EXPECTED_CONTRACTORS[contractor.name]
            assert contractor.mode == Mode.LIVE
            assert contractor.fictional is True
            assert contractor.country == expected["country"]
            assert contractor.languages == expected["languages"]
            assert contractor.approval_status == ApprovalStatus(expected["status"])
            assert region_code == expected["region"]
            assert coverage == CoverageLevel(expected["coverage"])
            assert contractor.legal_name
            assert contractor.notes
            assert contractor.cooperation_history
            assert capability_rows[str(contractor.id)] == expected["capabilities"]

            if expected["restricted"]:
                assert len(contractor.qualifications) == 1
                qualification = contractor.qualifications[0]
                assert qualification["type"] == "RESTRICTED_MATERIAL"
                assert qualification["verified"] is True
                assert qualification["verified_at"]
                assert qualification["evidence_ref"].startswith("FICTIONAL-")
            else:
                assert contractor.qualifications == []

        per_region = dict(
            session.execute(
                select(Region.code, func.count(ContractorRegion.id))
                .join(ContractorRegion, ContractorRegion.region_id == Region.id)
                .group_by(Region.code)
            ).all()
        )
        assert per_region == dict.fromkeys(
            {"SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL"}, 3
        )


def test_negative_shortlist_contractors_and_restricted_qualification(
    session_factory: sessionmaker[Session], loaded
) -> None:
    with session_factory() as session:
        statuses = {
            contractor.name: contractor.approval_status.value
            for contractor in session.scalars(select(Contractor))
        }
        assert {name for name, status in statuses.items() if status != "APPROVED"} == {
            "Selva Legal S.A.S.",
            "Deccan Timber Associates",
            "Pearl River Reclaimed Timber",
        }
        assert statuses["Selva Legal S.A.S."] == "PENDING"
        assert statuses["Deccan Timber Associates"] == "SUSPENDED"
        assert statuses["Pearl River Reclaimed Timber"] == "PENDING"

        restricted = {
            contractor.name
            for contractor in session.scalars(select(Contractor))
            if contractor.qualifications
        }
        assert restricted == {
            "VerdeOrigen Ltda",
            "Belize Hardwood Partners",
            "Western Ghats Woodworks",
            "Yunnan Fine Woods",
            "Malaya Timber Recovery",
        }
