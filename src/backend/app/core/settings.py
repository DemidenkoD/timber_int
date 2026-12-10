"""Application configuration.

Only Phase 1 settings are defined here. Values are read from the process
environment (Docker Compose passes them via ``env_file``); no ``.env`` file is
read implicitly, so tests never depend on a developer's local secrets.

Secrets (``DATABASE_URL``, ``JWT_SECRET``, ``ADMIN_PASSWORD``, the optional
``DEMO_PASSWORD_*`` demo credentials, ``OPENWEATHERMAP_API_KEY``) use
``SecretStr`` so accidental ``repr()``/logging cannot leak credentials. No AI
setting is imported here (C-01): Phase 2 configuration lives in its own module.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    AliasChoices,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings sourced exclusively from environment variables."""

    model_config = SettingsConfigDict(
        extra="ignore",
        case_sensitive=False,
        frozen=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    jwt_secret: SecretStr
    storage_path: Path = Path("./storage")
    fixtures_dir: Path = Path("src/fixtures")
    replay_mode: bool = False
    #: Single source of REPLAY time (P1-16, AC-17). Every replay rule,
    #: correlation and pipeline call uses this instant as ``as_of``; no replay
    #: path may fall back to the wall clock. ``replay_mode`` without this value
    #: fails validation at startup (see the model validator below).
    replay_now: datetime | None = None

    # Authentication and the single env-seeded operator (D-24, PD-03).
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_hours: int = 8
    seed_admin: bool = True
    admin_username: str = "admin"
    admin_password: SecretStr | None = None
    admin_roles: str = "admin,manager"
    admin_display_name: str = "Demo Operator"

    # Optional local-only demo accounts (ADR-0015 / D-47, T1-04b). One env-only
    # password per regional login; absent values skip that account at seed time
    # and are never logged. The five accounts live in
    # ``src/fixtures/auth/users.local.example.json`` (password-free).
    demo_password_sam_amz: SecretStr | None = None
    demo_password_lat_gulf: SecretStr | None = None
    demo_password_ind_wgh: SecretStr | None = None
    demo_password_chn_yun: SecretStr | None = None
    demo_password_sea_isl: SecretStr | None = None

    # Weather and map refresh cadence (D-22).
    open_meteo_base_url: str = "https://api.open-meteo.com/v1"
    forecast_refresh_minutes: int = 60
    warnings_refresh_minutes: int = 15
    openweathermap_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENWEATHERMAP_API_KEY", "openweathermap_key"),
    )
    owm_map_refresh_minutes: int = 10
    owm_tile_cache_ttl_seconds: int = 10_800
    map_style_url: str = "https://tiles.openfreemap.org/styles/liberty"

    # Deterministic case rules (PD-04, PD-05, PD-07).
    case_detected_ttl_days: int = 14
    priority_weight_severity: float = 0.30
    priority_weight_urgency: float = 0.25
    priority_weight_demand: float = 0.25
    priority_weight_freshness: float = 0.20
    retention_forecast_days: int = 90
    retention_record_days: int = 365

    @field_validator("replay_now")
    @classmethod
    def _normalize_replay_now(cls, value: datetime | None) -> datetime | None:
        """Require an explicit, timezone-aware REPLAY clock.

        A naive instant would be silently interpreted with the server's local
        zone, so it is rejected rather than guessed. An aware non-UTC instant is
        normalised to UTC, which is the instant the domain model stores.
        """

        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(
                "REPLAY_NOW must include an explicit UTC offset (for example 2026-12-06T00:30:00Z)"
            )
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _require_replay_clock(self) -> Settings:
        """Fail fast when replay is enabled without a deterministic clock.

        A silent wall-clock fallback would make a replay rerun irreproducible
        and mix real time into the synthetic namespace (C-04, AC-17).
        """

        if self.replay_mode and self.replay_now is None:
            raise ValueError(
                "REPLAY_MODE=true requires REPLAY_NOW to be set to a "
                "timezone-aware UTC instant; there is no wall-clock fallback "
                "for replay"
            )
        return self

    @property
    def admin_role_list(self) -> tuple[str, ...]:
        """Configured roles for the seeded operator, normalised and de-duplicated."""

        seen: dict[str, None] = {}
        for raw in self.admin_roles.split(","):
            role = raw.strip().lower()
            if role:
                seen.setdefault(role, None)
        return tuple(seen)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached settings instance (validates on first use)."""

    return Settings()
