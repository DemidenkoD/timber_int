"""Brazil INMET official warning adapter (GeoJSON ``avisos/ativos``)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from .base import WarningAdapterBase
from .cap import parse_aware_datetime
from .http import AllowedURL
from .types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "inmet"
DEFAULT_URL = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
ATTRIBUTION = "INMET — Instituto Nacional de Meteorologia (Brazil)"
INMET_TZ = timezone(timedelta(hours=-3))

_SEVERITY_BY_TEXT = {
    "perigo potencial": "Moderate",
    "perigo": "Severe",
    "grande perigo": "Extreme",
}
_SEVERITY_BY_COLOUR = {
    "#fffe00": "Moderate",
    "#ffa500": "Severe",
    "#ff0000": "Extreme",
}


def map_inmet_severity(
    severity_text: str | None,
    colour: str | None = None,
) -> str | None:
    """Map INMET Portuguese severity/colour to the CAP severity vocabulary."""

    text = (severity_text or "").strip().casefold()
    if text:
        if text in _SEVERITY_BY_TEXT:
            return _SEVERITY_BY_TEXT[text]
        if "grande perigo" in text:
            return "Extreme"
        if "perigo potencial" in text:
            return "Moderate"
        if "perigo" in text:
            return "Severe"
    colour_key = (colour or "").strip().casefold()
    return _SEVERITY_BY_COLOUR.get(colour_key)


def _combine_utc(
    date_value: object,
    time_value: object,
    *,
    assume_tz: timezone = INMET_TZ,
) -> datetime | None:
    parsed_date = parse_aware_datetime(str(date_value) if date_value else None)
    if parsed_date is None:
        return None
    if time_value is None:
        return parsed_date
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(time_value).strip())
    if match is None:
        return parsed_date
    hour, minute, second = (int(part or 0) for part in match.groups())
    local = datetime(
        parsed_date.year,
        parsed_date.month,
        parsed_date.day,
        hour,
        minute,
        second,
        tzinfo=assume_tz,
    )
    return local.astimezone(UTC)


def _parse_geometry(value: object) -> tuple[dict[str, Any] | None, WarningError | None]:
    if value is None or value == "":
        return None, None
    payload = value
    if isinstance(value, str):
        try:
            payload = json.loads(value)
        except json.JSONDecodeError:
            return None, WarningError(
                code="invalid_geometry",
                message="INMET polygon field is not valid JSON",
            )
    if not isinstance(payload, dict):
        return None, WarningError(
            code="invalid_geometry",
            message="INMET polygon field is not a GeoJSON object",
        )
    if payload.get("type") == "Feature":
        payload = payload.get("geometry")
    if not isinstance(payload, dict) or payload.get("type") not in {
        "Polygon",
        "MultiPolygon",
    }:
        return None, WarningError(
            code="invalid_geometry",
            message="INMET polygon field is not a Polygon/MultiPolygon",
        )
    if "coordinates" not in payload:
        return None, WarningError(
            code="invalid_geometry",
            message="INMET polygon field has no coordinates",
        )
    return payload, None


def _join_text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (list, tuple)):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return " ".join(parts) or None
    return str(value).strip() or None


def _map_item(
    item: dict[str, Any],
    *,
    fetched_at: datetime,
    mode: Mode,
    ingestion_run_id: str | None,
) -> tuple[WarningRecord | None, list[WarningError]]:
    errors: list[WarningError] = []
    source_record_id = item.get("codigo") or item.get("id_aviso") or item.get("id")
    if source_record_id is None or str(source_record_id).strip() == "":
        return None, [
            WarningError(
                code="missing_identifier",
                message="INMET warning has no codigo/id_aviso/id",
            )
        ]
    source_record_id = str(source_record_id)

    valid_from = (
        parse_aware_datetime(item.get("inicio"), assume_tz=INMET_TZ)
        or _combine_utc(item.get("data_inicio"), item.get("hora_inicio"))
        or fetched_at
    )
    valid_to = parse_aware_datetime(item.get("fim"), assume_tz=INMET_TZ) or _combine_utc(
        item.get("data_fim"), item.get("hora_fim")
    )
    if valid_to is not None and valid_to <= valid_from:
        errors.append(
            WarningError(
                code="invalid_validity",
                message="INMET end time is not after the start time",
                source_record_id=source_record_id,
            )
        )
        valid_to = None

    area_geojson, geometry_error = _parse_geometry(item.get("poligono"))
    if geometry_error is not None:
        errors.append(
            WarningError(
                code=geometry_error.code,
                message=geometry_error.message,
                source_record_id=source_record_id,
            )
        )

    encerrado = bool(item.get("encerrado"))
    alterado = bool(item.get("alterado"))
    reference = item.get("referencia")
    if encerrado or (valid_to is not None and valid_to <= fetched_at):
        status = AlertStatus.EXPIRED
    elif alterado or reference:
        status = AlertStatus.UPDATED
    else:
        status = AlertStatus.ACTIVE

    description_parts = [
        _join_text(item.get("riscos")),
        _join_text(item.get("instrucoes")),
    ]
    description = " ".join(part for part in description_parts if part) or None
    area_description = _join_text(item.get("estados"))

    record = WarningRecord(
        provider=PROVIDER_ID,
        source_record_id=source_record_id,
        alert_type=_join_text(item.get("descricao")),
        severity=map_inmet_severity(
            _join_text(item.get("severidade")),
            _join_text(item.get("aviso_cor")),
        ),
        urgency=None,
        certainty=None,
        headline=_join_text(item.get("descricao")),
        description=description,
        area_geojson=area_geojson,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=None,
        language="pt-BR",
        fetched_at=fetched_at,
        mode=mode,
        ingestion_run_id=ingestion_run_id,
        area_description=area_description,
        provider_attribution=ATTRIBUTION,
    )
    return record, errors


class InmetWarningProvider(WarningAdapterBase):
    """Adapter for ``https://apiprevmet3.inmet.gov.br/avisos/ativos``."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = ("SAM-AMZ",)
    ATTRIBUTION = ATTRIBUTION
    DEFAULT_LANGUAGE = "pt-BR"
    ALLOWED_URLS = (AllowedURL("apiprevmet3.inmet.gov.br", ("/avisos/ativos",)),)

    def __init__(self, *, url: str = DEFAULT_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._url = url

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        self._validate_region(region_code)
        fetched_at = self._now()
        result = await self._get(self._url, accept="application/json")
        if result.not_modified:
            return self._not_modified_batch(
                fetched_at=fetched_at,
                mode=mode,
                requests_made=result.attempts,
            )
        if not result.ok:
            return self._failure_batch(result, fetched_at=fetched_at, mode=mode)

        try:
            payload = json.loads(result.text)
        except (TypeError, ValueError):
            return self._failure_batch(
                result,
                fetched_at=fetched_at,
                mode=mode,
                code="invalid_json",
                message="INMET response was not valid JSON",
            )

        items: list[Any] = []
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            if isinstance(payload.get("features"), list):
                items = list(payload["features"])
            else:
                for key in ("hoje", "futuro", "avisos"):
                    value = payload.get(key)
                    if isinstance(value, list):
                        items.extend(value)
        if not items and isinstance(payload, dict):
            list_values = [value for value in payload.values() if isinstance(value, list)]
            items = [item for value in list_values for item in value]
        if not items:
            return self._new_batch(
                records=(),
                errors=(),
                health=FeedHealth.OK,
                fetched_at=fetched_at,
                mode=mode,
                requests_made=result.attempts,
            )

        records: list[WarningRecord] = []
        errors: list[WarningError] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(
                    WarningError(
                        code="invalid_item",
                        message=f"INMET item {index} is not an object",
                    )
                )
                continue
            if item.get("type") == "Feature" and isinstance(item.get("properties"), dict):
                properties = dict(item["properties"])
                properties.setdefault("poligono", item.get("geometry"))
                item = properties
            record, item_errors = _map_item(
                item,
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=None,
            )
            errors.extend(item_errors)
            if record is not None:
                records.append(record)

        return self._new_batch(
            records=records,
            errors=errors,
            health=self._health(records, errors),
            fetched_at=fetched_at,
            mode=mode,
            requests_made=result.attempts,
        )


__all__ = [
    "ATTRIBUTION",
    "DEFAULT_URL",
    "INMET_TZ",
    "PROVIDER_ID",
    "InmetWarningProvider",
    "map_inmet_severity",
]
