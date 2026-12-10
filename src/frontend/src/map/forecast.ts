import type { MonitoringPoint } from '@/lib/api';

/**
 * Exact response shape of `GET /regions/{region_id}/weather/forecast` (T1-06b).
 * Field names are fixed by the backend; there is no alias mapping. Units are
 * °C, km/h and mm. Every active region point is present, including rows with
 * `data_state = NO_DATA` whose weather and provenance fields are all null.
 */
export type ForecastFreshness = 'FRESH' | 'STALE' | 'UNKNOWN';
export type ForecastDataState = 'PRESENT' | 'PARTIAL' | 'NO_DATA' | 'UNKNOWN';
export type ForecastPointDataState = 'PRESENT' | 'NO_DATA';

export interface ForecastPoint {
  pointId: string;
  pointName: string;
  latitude: number | null;
  longitude: number | null;
  validFrom: string | null;
  validTo: string | null;
  temperatureC: number | null;
  windSpeedKmh: number | null;
  windGustKmh: number | null;
  precipitationMm: number | null;
  weatherCode: number | null;
  provider: string | null;
  sourceRecordId: string | null;
  fetchedAt: string | null;
  ingestionRunId: string | null;
  freshness: ForecastFreshness;
  dataState: ForecastPointDataState;
}

export interface ForecastEnvelope {
  regionId: string | null;
  mode: string | null;
  at: string | null;
  /** Start of the UTC hour the server answered for. */
  targetTime: string | null;
  latestFetchedAt: string | null;
  dataState: ForecastDataState;
  freshness: ForecastFreshness;
  points: ForecastPoint[];
}

export const EMPTY_FORECAST: ForecastEnvelope = {
  regionId: null,
  mode: null,
  at: null,
  targetTime: null,
  latestFetchedAt: null,
  dataState: 'UNKNOWN',
  freshness: 'UNKNOWN',
  points: [],
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim().length > 0 ? value : null;
}

function numberOrNull(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function freshnessOf(value: unknown): ForecastFreshness {
  if (value === 'FRESH' || value === 'STALE' || value === 'UNKNOWN') {
    return value;
  }
  return 'UNKNOWN';
}

function dataStateOf(value: unknown): ForecastDataState {
  if (
    value === 'PRESENT' ||
    value === 'PARTIAL' ||
    value === 'NO_DATA'
  ) {
    return value;
  }
  return 'UNKNOWN';
}

function pointOf(row: unknown): ForecastPoint | null {
  if (!isRecord(row)) return null;
  const pointId = text(row.point_id);
  if (pointId === null) return null;
  return {
    pointId,
    pointName: text(row.point_name) ?? '',
    latitude: numberOrNull(row.latitude),
    longitude: numberOrNull(row.longitude),
    validFrom: text(row.valid_from),
    validTo: text(row.valid_to),
    temperatureC: numberOrNull(row.temperature_c),
    windSpeedKmh: numberOrNull(row.wind_speed_kmh),
    windGustKmh: numberOrNull(row.wind_gust_kmh),
    precipitationMm: numberOrNull(row.precipitation_mm),
    weatherCode: numberOrNull(row.weather_code),
    provider: text(row.provider),
    sourceRecordId: text(row.source_record_id),
    fetchedAt: text(row.fetched_at),
    ingestionRunId: text(row.ingestion_run_id),
    freshness: freshnessOf(row.freshness),
    dataState: row.data_state === 'PRESENT' ? 'PRESENT' : 'NO_DATA',
  };
}

/**
 * Validate the frozen response. The server's `freshness` and `data_state` are
 * copied verbatim — this adapter never upgrades UNKNOWN/NO_DATA to PARTIAL.
 */
export function normalizeForecast(payload: unknown): ForecastEnvelope {
  if (!isRecord(payload)) return { ...EMPTY_FORECAST };

  const rawPoints = Array.isArray(payload.points) ? payload.points : [];
  const points = rawPoints
    .map(pointOf)
    .filter((point): point is ForecastPoint => point !== null);

  return {
    regionId: text(payload.region_id),
    mode: text(payload.mode),
    at: text(payload.at),
    targetTime: text(payload.target_time),
    latestFetchedAt: text(payload.latest_fetched_at),
    dataState: dataStateOf(payload.data_state),
    freshness: freshnessOf(payload.freshness),
    points,
  };
}

/** Exact `point_id` match only — never attach a row to a nearby site. */
export function forecastForPoint(
  points: readonly ForecastPoint[],
  point: Pick<MonitoringPoint, 'id'>,
): ForecastPoint | null {
  return points.find((row) => row.pointId === point.id) ?? null;
}

export function forecastSummary(value: ForecastPoint | null): string {
  if (value === null) return 'UNKNOWN';
  if (value.dataState === 'NO_DATA') return 'NO DATA';

  const parts: string[] = [];
  if (value.temperatureC !== null) {
    parts.push(`${value.temperatureC.toFixed(1)} °C`);
  }
  if (value.windSpeedKmh !== null) {
    parts.push(`wind ${value.windSpeedKmh.toFixed(1)} km/h`);
  }
  if (value.windGustKmh !== null) {
    parts.push(`gust ${value.windGustKmh.toFixed(1)} km/h`);
  }
  if (value.precipitationMm !== null) {
    parts.push(`precip ${value.precipitationMm.toFixed(1)} mm`);
  }
  if (value.weatherCode !== null) {
    parts.push(`WMO ${value.weatherCode}`);
  }
  return parts.length > 0 ? parts.join(' · ') : 'UNKNOWN';
}
