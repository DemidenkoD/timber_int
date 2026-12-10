"""Explicit request/response schemas for the auth and user-administration surface.

Responses are constructed field by field (never dumped from the ORM object), so
``password_hash`` cannot leak even if a model gains a new column later (C-10).
The admin request schemas forbid unknown properties: ``username`` and
``password`` are deliberately absent from ``UserUpdate``, so supplying either is
``422`` rather than a silent no-op (D-65).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.permissions import PermissionGrant
from app.auth.roles import UserRoleValue
from app.auth.types import ALL_REGIONS

#: Contract ``UserCreate.username``: lower-case storage form only.
_USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"
#: Contract floor for an admin-supplied initial password.
_PASSWORD_MIN_LENGTH = 8
_PASSWORD_MAX_LENGTH = 128


def _check_unique(values: list[object], field: str) -> None:
    if len(values) != len({str(value) for value in values}):
        raise ValueError(f"{field} must not contain duplicate values")


def _check_region_marker(region_ids: list[str]) -> None:
    """``["*"]`` is the cover-all marker and must be used on its own.

    It is accepted on its own only; a mixed list would be ambiguous about
    whether the caller meant every region or a subset (D-47, contract
    ``UserCreate.region_ids``). The role requirement is checked in the service,
    which knows the target's effective roles on a partial PATCH.
    """

    if ALL_REGIONS in region_ids and region_ids != [ALL_REGIONS]:
        raise ValueError("The all-regions marker must be the only region id")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    username: str
    display_name: str
    roles: list[str]
    region_ids: list[str]
    #: Region codes for the region tab bar. ``["*"]``-scoped users get every
    #: LIVE region code; an empty list means no permitted region.
    region_codes: list[str]
    active: bool
    #: Stored grants (D-65), reconstructed from the user row per request.
    permissions: list[PermissionGrant]
    #: The grants the server will honour, i.e. narrowed by the role check.
    effective_permissions: list[PermissionGrant]


class TokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserResponse


class UserOut(BaseModel):
    """One account without its password hash (contract ``UserOut``)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    username: str
    display_name: str
    roles: list[str]
    region_ids: list[str]
    region_codes: list[str]
    active: bool
    permissions: list[PermissionGrant]
    effective_permissions: list[PermissionGrant]
    created_at: datetime
    updated_at: datetime


class UserListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = Field(ge=0)
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    items: list[UserOut]


class UserCreate(BaseModel):
    """Admin-supplied account creation (contract ``UserCreate``)."""

    model_config = ConfigDict(extra="forbid")

    username: Annotated[
        str,
        Field(min_length=3, max_length=64, pattern=_USERNAME_PATTERN),
    ]
    display_name: Annotated[str, Field(min_length=1, max_length=128)]
    #: ``writeOnly`` in the contract: hashed server-side and never echoed,
    #: logged or audited. The value is not represented on any response model.
    password: Annotated[
        str, Field(min_length=_PASSWORD_MIN_LENGTH, max_length=_PASSWORD_MAX_LENGTH)
    ]
    roles: Annotated[list[UserRoleValue], Field(min_length=1)]
    region_ids: list[str]
    #: Optional so an omitted field means read-only (``[]``). Supplying an
    #: explicit grant is allowed; the contract's default is ``[]``.
    permissions: list[PermissionGrant] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_collections(self) -> Self:
        _check_unique(self.roles, "roles")
        _check_unique(self.permissions, "permissions")
        _check_region_marker(self.region_ids)
        return self


class UserUpdate(BaseModel):
    """Partial account update (contract ``UserUpdate``).

    ``username`` and ``password`` are not part of this schema; ``extra=
    "forbid"`` makes supplying either — or any unknown property — ``422``.
    """

    model_config = ConfigDict(extra="forbid")

    display_name: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    active: bool | None = None
    roles: Annotated[list[UserRoleValue], Field(min_length=1)] | None = None
    region_ids: list[str] | None = None
    permissions: list[PermissionGrant] | None = None

    @model_validator(mode="after")
    def _validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("PATCH requires at least one field")
        # Every contract field is typed non-nullable; an explicit JSON null is
        # a validation error rather than "leave unchanged".
        for name in self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        if self.roles is not None:
            _check_unique(self.roles, "roles")
        if self.permissions is not None:
            _check_unique(self.permissions, "permissions")
        if self.region_ids is not None:
            _check_region_marker(self.region_ids)
        return self


__all__ = [
    "LoginRequest",
    "TokenResponse",
    "UserCreate",
    "UserListResponse",
    "UserOut",
    "UserResponse",
    "UserUpdate",
]
