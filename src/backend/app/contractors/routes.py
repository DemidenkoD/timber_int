"""Contractor CRM routes (P1-08, BR-03).

* ``GET  /api/v1/regions/{region_id}/contractors`` — region-scoped directory.
* ``GET  /api/v1/contractors/{contractor_id}``     — full detail.
* ``POST /api/v1/contractors``                     — specialist create.
* ``PATCH /api/v1/contractors/{contractor_id}``    — notes/qualifications;
  approval status is restricted to ``manager``/``admin``.
* ``POST /api/v1/contractors/{contractor_id}/contacts`` — append contact log.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentUserDep, require_roles
from app.auth.types import CurrentUser
from app.contractors import service
from app.contractors.schemas import (
    ContactIn,
    ContactOut,
    ContractorCreate,
    ContractorDetail,
    ContractorListResponse,
    ContractorUpdate,
    RegionRef,
)
from app.db.session import get_session
from app.models.enums import ApprovalStatus, Mode

router = APIRouter(tags=["contractors"])

SessionDep = Annotated[Session, Depends(get_session)]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE)"),
]

#: Directory writes are available to every operational role. Approval status
#: changes are narrowed further inside the service to manager/admin.
WriteUser = Annotated[CurrentUser, Depends(require_roles("specialist", "manager", "admin"))]


@router.get(
    "/regions/{region_id}/contractors",
    response_model=ContractorListResponse,
    summary="Contractor directory for one region",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Region is outside the caller scope"},
        status.HTTP_404_NOT_FOUND: {"description": "Region does not exist"},
    },
)
def list_region_contractors(
    region_id: uuid.UUID,
    user: CurrentUserDep,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
    approval_status: Annotated[
        ApprovalStatus | None,
        Query(alias="status", description="Approval status filter"),
    ] = None,
    capability: Annotated[str | None, Query(max_length=64)] = None,
    language: Annotated[str | None, Query(max_length=35)] = None,
    q: Annotated[str | None, Query(max_length=255)] = None,
) -> ContractorListResponse:
    region = service.resolve_region_for_user(session, user, region_id, mode)
    items = service.list_contractors(
        session,
        region,
        mode=mode,
        status=approval_status,
        capability=capability,
        language=language,
        q=q,
    )
    return ContractorListResponse(
        region=RegionRef(id=region.id, code=region.code, name=region.name),
        count=len(items),
        items=items,
    )


@router.get(
    "/contractors/{contractor_id}",
    response_model=ContractorDetail,
    summary="Contractor detail, qualifications and contact log",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Contractor not found or out of scope"}},
)
def get_contractor(
    contractor_id: uuid.UUID,
    user: CurrentUserDep,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> ContractorDetail:
    return service.detail_for(session, user, contractor_id, mode)


@router.post(
    "/contractors",
    response_model=ContractorDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fictional contractor",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Out-of-scope region or approval status above PENDING"
        },
    },
)
def create_contractor(
    payload: ContractorCreate,
    user: WriteUser,
    session: SessionDep,
) -> ContractorDetail:
    contractor = service.create_contractor(session, user, payload)
    session.commit()
    return service.detail_of(session, user, contractor)


@router.patch(
    "/contractors/{contractor_id}",
    response_model=ContractorDetail,
    summary="Edit notes, qualifications or contact details",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Approval status requires manager/admin"},
        status.HTTP_404_NOT_FOUND: {"description": "Contractor not found or out of scope"},
    },
)
def update_contractor(
    contractor_id: uuid.UUID,
    payload: ContractorUpdate,
    user: WriteUser,
    session: SessionDep,
) -> ContractorDetail:
    contractor = service.get_visible_contractor(session, user, contractor_id, for_update=True)
    service.update_contractor(session, user, contractor, payload)
    session.commit()
    return service.detail_of(session, user, contractor)


@router.post(
    "/contractors/{contractor_id}/contacts",
    response_model=ContactOut,
    status_code=status.HTTP_201_CREATED,
    summary="Append a manual contact attempt and optional reply",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Contractor not found or out of scope"}},
)
def log_contractor_contact(
    contractor_id: uuid.UUID,
    payload: ContactIn,
    user: WriteUser,
    session: SessionDep,
) -> ContactOut:
    contractor = service.get_visible_contractor(session, user, contractor_id, for_update=True)
    contact = service.log_contact(session, user, contractor, payload)
    session.commit()
    return contact


__all__ = ["router"]
