"""Timber catalogue routes (P1-07, BR-02, C-15, D-17/D-34/D-37).

Frozen contract paths (``docs/contracts/openapi.yaml``):

* ``GET    /api/v1/regions/{region_id}/species``            — operational,
  region-scoped, only species with a presence row for that region.
* ``GET    /api/v1/regions/{region_id}/species/{species_id}`` — operational
  detail; only that region's broad distribution is returned.
* ``GET    /api/v1/admin/species``                          — unscoped admin list.
* ``GET    /api/v1/admin/species/{species_id}``             — unscoped admin detail.
* ``POST   /api/v1/admin/species``                          — specialist/manager/admin.
* ``PATCH  /api/v1/admin/species/{species_id}``             — specialist/manager/admin.
* ``DELETE /api/v1/admin/species/{species_id}``             — admin only, 409 on dependents.
* ``POST   /api/v1/admin/species/import``                   — manager/admin, dry run default.

Operational reads require the nested region path and accept ``mode`` (default
``LIVE``); a region outside the caller's scope is ``403``, an unknown region in
the requested namespace is ``404``, and malformed input is ``422``. The module
router is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.catalogue import service
from app.catalogue.importer import import_catalogue
from app.catalogue.schemas import (
    MAX_PAGE_SIZE,
    AdminSpeciesDetailResponse,
    AdminSpeciesListResponse,
    CatalogueDetailResponse,
    CatalogueListResponse,
    CitesAppendix,
    DeleteResponse,
    ImportReport,
    ImportRequest,
    SpeciesCreate,
    SpeciesPatch,
    SpeciesWriteResponse,
)
from app.core.errors import NotFound
from app.db.session import get_session
from app.models.enums import Mode, PresenceStatus

router = APIRouter(tags=["catalogue"])

SessionDep = Annotated[Session, Depends(get_session)]

#: ``specs/06`` §2: view catalogue and create/edit species are allowed to all
#: three operational roles; deletion and the global editor are admin-only.
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
WriteUser = Annotated[CurrentUser, Depends(require_roles("specialist", "manager", "admin"))]
#: Bulk import writes many records at once, so it is restricted to the two
#: supervisory roles (the UI hides it from specialists for the same reason).
ImportUser = Annotated[CurrentUser, Depends(require_roles("manager", "admin"))]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]
ModeQuery = Annotated[Mode, Query(description="LIVE (default) or REPLAY namespace")]


@router.get(
    "/regions/{region_id}/species",
    response_model=CatalogueListResponse,
    summary="Region-scoped timber catalogue presence",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Region outside the caller's scope"},
        status.HTTP_404_NOT_FOUND: {"description": "Unknown region in this mode"},
        422: {"description": "Malformed region id, mode or filter value"},
    },
)
def list_region_species(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
    q: Annotated[str | None, Query(max_length=255, description="Name or family")] = None,
    cites_appendix: Annotated[CitesAppendix | None, Query()] = None,
    conservation_status: Annotated[str | None, Query(max_length=128)] = None,
    use: Annotated[str | None, Query(max_length=64)] = None,
    presence_status: Annotated[PresenceStatus | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
) -> CatalogueListResponse:
    return service.list_species(
        session,
        user,
        region_id,
        mode=mode,
        q=q,
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        use=use,
        presence_status=presence_status,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/regions/{region_id}/species/{species_id}",
    response_model=CatalogueDetailResponse,
    summary="One species with the requested region's broad presence",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Region outside the caller's scope"},
        status.HTTP_404_NOT_FOUND: {"description": "Unknown region or species"},
    },
)
def get_region_species(
    region_id: uuid.UUID,
    species_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> CatalogueDetailResponse:
    return service.get_species_detail(session, user, species_id, region_id, mode=mode)


@router.post(
    "/admin/species/import",
    response_model=ImportReport,
    summary="Import a curated CSV/JSON catalogue (dry run by default)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Role not permitted or a row references an out-of-scope region"
        },
        422: {"description": "Invalid payload; a real import writes nothing"},
    },
)
def import_catalogue_route(
    payload: ImportRequest,
    user: ImportUser,
    session: SessionDep,
) -> ImportReport:
    report = import_catalogue(session, user, payload)
    if not payload.dry_run:
        session.commit()
    return report


@router.get(
    "/admin/species",
    response_model=AdminSpeciesListResponse,
    summary="Global timber catalogue for the admin editor",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
    },
)
def list_admin_species(
    user: AdminUser,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=255, description="Name or family")] = None,
    cites_appendix: Annotated[CitesAppendix | None, Query()] = None,
    conservation_status: Annotated[str | None, Query(max_length=128)] = None,
    use: Annotated[str | None, Query(max_length=64)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
) -> AdminSpeciesListResponse:
    return service.list_admin_species(
        session,
        user,
        q=q,
        cites_appendix=cites_appendix,
        conservation_status=conservation_status,
        use=use,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/admin/species/{species_id}",
    response_model=AdminSpeciesDetailResponse,
    summary="Global catalogue record for the admin editor",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_404_NOT_FOUND: {"description": "Species not found"},
    },
)
def get_admin_species(
    species_id: uuid.UUID,
    user: AdminUser,
    session: SessionDep,
) -> AdminSpeciesDetailResponse:
    return service.get_admin_species(session, user, species_id)


@router.post(
    "/admin/species",
    response_model=SpeciesWriteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a species, its broad distribution and regulatory references",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Out-of-scope distribution region"},
        status.HTTP_409_CONFLICT: {"description": "Scientific name already exists"},
        422: {"description": "Unknown region, invalid enum or any coordinate field"},
    },
)
def create_catalogue_species(
    payload: SpeciesCreate,
    user: WriteUser,
    session: SessionDep,
) -> SpeciesWriteResponse:
    result = service.create_species(session, user, payload)
    session.commit()
    return result


@router.patch(
    "/admin/species/{species_id}",
    response_model=SpeciesWriteResponse,
    summary="Edit species fields and replace distribution/regulatory references",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Out-of-scope distribution region"},
        status.HTTP_404_NOT_FOUND: {"description": "Species not found"},
        status.HTTP_409_CONFLICT: {"description": "Scientific name already exists"},
    },
)
def update_catalogue_species(
    species_id: uuid.UUID,
    payload: SpeciesPatch,
    user: WriteUser,
    session: SessionDep,
) -> SpeciesWriteResponse:
    species = service.load_species(session, species_id, for_update=True)
    if species is None:
        raise NotFound("Species not found")
    result = service.update_species(session, user, species, payload)
    session.commit()
    return result


@router.delete(
    "/admin/species/{species_id}",
    response_model=DeleteResponse,
    summary="Delete a species with no dependents (admin only)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_404_NOT_FOUND: {"description": "Species not found"},
        status.HTTP_409_CONFLICT: {
            "description": "A stockpile row or case species line references the species"
        },
    },
)
def delete_catalogue_species(
    species_id: uuid.UUID,
    user: AdminUser,
    session: SessionDep,
) -> DeleteResponse:
    species = service.load_species(session, species_id, for_update=True)
    if species is None:
        raise NotFound("Species not found")
    service.delete_species(session, user, species)
    session.commit()
    return DeleteResponse(id=species_id)


__all__ = ["router"]
