import type {
  CaseRecord,
  GeoJsonGeometry,
  InternalAlert,
  MonitoringPoint,
  OfficialWarning,
  RegionRecord,
} from '@/lib/api';
import type { MapLayerId } from '@/map/layers';
import {
  SEVERITY_RANK,
  classifySeverity,
  type SeverityClass,
} from '@/lib/severity';
import { statusLabel } from '@/shell/statusLabel';

export { classifySeverity, type SeverityClass };

/**
 * Radius, in kilometres, of the approximate zone ring drawn when a hazard is
 * only a point (provider point warning) or is evaluated at a sampled location
 * (internal alert). It is a fixed display approximation — never an observed
 * extent, never a model radius, never a buffer of a measured area.
 */
export const APPROXIMATION_RING_RADIUS_KM = 15;

/** Fixed segment count for the approximate ring; a smooth circle would imply a measured radius. */
export const APPROXIMATION_RING_SEGMENTS = 14;

export interface MapFeature {
  id: string;
  layer: MapLayerId;
  kind: string;
  name: string;
  time: string;
  severity: string;
  source: string;
  freshness: string;
  priority?: string;
  /** Carried from `priority_components.score_state`; never inferred from text. */
  scoreState?: 'COMPUTED' | 'PARTIAL' | 'UNKNOWN';
  /**
   * Severity bucket used only for the map colour. The raw provider label stays
   * in `severity`; `UNKNOWN` is rendered with a neutral, labelled style.
   */
  severityClass?: SeverityClass;
  note?: string;
  areaUnknown?: boolean;
  /**
   * Number of AREA UNKNOWN warning records presentation-grouped onto one
   * region-level marker (D-100). Only set when the group holds more than one
   * record; a lone record stays `undefined` and draws no count badge.
   */
  groupSize?: number;
  /**
   * True when the drawn polygon is an approximate ring around a point rather
   * than provider geometry. The ring is a display approximation, never an
   * observed extent, and the copy must say so.
   */
  approxZone?: boolean;
  /** Centre of the approximate ring in GeoJSON order `[lon, lat]`. */
  zoneCenter?: [number, number];
  zoneRadiusKm?: number;
  /** True only for unassigned global overlay events (context, not a region row). */
  isGlobalOverlay?: boolean;
  /** Weather-alert id used by the manual quick-open action (never inferred). */
  alertId?: string;
  alertType?: string;
  /** Stored warning assignment; `null` = unassigned. */
  alertRegionId?: string | null;
  pointId?: string;
  pointName?: string;
  /**
   * D-95: a case marker whose representative point is not available sits on a
   * labelled deterministic centroid offset. The popup must say
   * `LOCATION UNKNOWN — centroid fallback`; the offset is not a real location.
   */
  locationUnknown?: boolean;
  /** Name of a case's representative point (never used for weather chrome). */
  casePointName?: string;
  status?: string;
  description?: string | null;
  ruleId?: string;
  thresholdId?: string;
  thresholdVersion?: number;
  ruleFacts?: Record<string, unknown>;
  fetchedAt?: string;
  latestVersion?: number;
  flags?: {
    expiryUnknown?: boolean;
    stale?: boolean;
    partial?: boolean;
  };
  caseId?: string;
  geometry: GeoJsonGeometry | null;
}

export interface MapFeatureInput {
  region: RegionRecord | null;
  /**
   * Monitoring points are never drawn. They are the coordinate source for an
   * internal alert's approximate zone; a missing point never invents one.
   */
  points: MonitoringPoint[] | null;
  warnings: OfficialWarning[] | null;
  /**
   * `RegionWarningsResponse.overlay.events`: unassigned global overlay rows
   * absent from `warnings` (ADR-0018 §9.1). Appended after `warnings` so the
   * accessible table cannot drift from the map.
   */
  overlayEvents?: OfficialWarning[] | null;
  alerts: InternalAlert[] | null;
  /** Active-case rows (OPEN/IN_PROGRESS/IN_TRANSPORT) for the default layer. */
  cases: readonly MapCaseInput[] | null;
  /**
   * D-96: terminal-case rows (FAILED/CLOSED) for the off-by-default historical
   * layer. `null`/absent means the layer is off or not loaded, and no historical
   * feature is drawn. Callers must not pass a row that is also in `cases`.
   */
  historicalCases?: readonly MapCaseInput[] | null;
  /**
   * State of the fuller case-list read (which carries the representative
   * point) while workspace rows still render. The fallback note then says the
   * point state is LOADING/FAILED, not that the case has no point.
   */
  casePointState?: 'LOADED' | 'LOADING' | 'FAILED';
}

/**
 * The minimum a case row must carry to be drawn. `CaseRecord` is structurally
 * assignable; the workspace projection is mapped to this shape so a failed
 * case-list read can still draw the active cases with the labelled fallback.
 */
export interface MapCaseInput {
  id: string;
  reference: string;
  status: string;
  /** Derived outcome (D-91); rendered verbatim, never re-derived. */
  outcome?: string;
  /** Server-published score; rendered verbatim, never re-derived here. */
  priority_score?: number;
  /** D-95 representative point; `null`/undefined means UNKNOWN. */
  point?: { name?: string; lat: number; lon: number } | null;
  priority_components?: CaseRecord['priority_components'];
  human_severity_override?: CaseRecord['human_severity_override'];
  created_at?: string | null;
}

export interface GeoJsonFeature {
  type: 'Feature';
  id: string;
  properties: Record<string, unknown>;
  geometry: GeoJsonGeometry;
}

export interface GeoJsonFeatureCollection {
  type: 'FeatureCollection';
  features: GeoJsonFeature[];
}

export type FeatureCollections = Record<MapLayerId, GeoJsonFeatureCollection>;

/**
 * A real stored geometry. `Point` is a provider-reported location, not an
 * area: it must never be relabelled `AREA UNKNOWN` or moved to the region
 * centre (ADR-0018 §3.1, §9.1).
 */
function isGeometry(value: unknown): value is GeoJsonGeometry {
  if (value === null || typeof value !== 'object') return false;
  const candidate = value as { type?: unknown; coordinates?: unknown };
  return (
    (candidate.type === 'Polygon' ||
      candidate.type === 'MultiPolygon' ||
      candidate.type === 'Point') &&
    candidate.coordinates !== undefined
  );
}

/**
 * Human-readable position in GeoJSON axis order `[lon, lat]`, displayed as
 * `<lat>°N/S, <lon>°E/W`. Returns `null` for a malformed point; the caller then
 * says the coordinates are UNKNOWN instead of inventing a number.
 */
export function formatPointLocation(geometry: GeoJsonGeometry | null): string | null {
  if (!geometry || geometry.type !== 'Point') return null;
  const coordinates = geometry.coordinates as unknown;
  if (!Array.isArray(coordinates) || coordinates.length < 2) return null;
  const lon = Number(coordinates[0]);
  const lat = Number(coordinates[1]);
  if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
  const latLabel = `${Math.abs(lat).toFixed(3)}°${lat >= 0 ? 'N' : 'S'}`;
  const lonLabel = `${Math.abs(lon).toFixed(3)}°${lon >= 0 ? 'E' : 'W'}`;
  return `${latLabel}, ${lonLabel}`;
}

function pointGeometry(lon: number, lat: number): GeoJsonGeometry {
  return { type: 'Point', coordinates: [lon, lat] };
}

const EARTH_RADIUS_KM = 6371.0088;
const KM_PER_DEGREE_LAT = (Math.PI / 180) * EARTH_RADIUS_KM;

/**
 * Build a 14-segment ring polygon around `[lon, lat]` with a fixed radius in
 * km — the approximate zone used when a hazard is only a point. This is
 * display geometry: it is not a provider polygon, not an observed extent and
 * not a measured area, and every caller labels it as an approximation.
 */
export function approximationZonePolygon(
  center: [number, number],
  radiusKm: number = APPROXIMATION_RING_RADIUS_KM,
  segments: number = APPROXIMATION_RING_SEGMENTS,
): GeoJsonGeometry {
  const [lon, lat] = center;
  const safeSegments = Math.max(8, Math.round(segments));
  const deltaLat = radiusKm / KM_PER_DEGREE_LAT;
  const cosLat = Math.max(Math.cos((lat * Math.PI) / 180), 1e-6);
  const deltaLon = deltaLat / cosLat;
  const ring: Array<[number, number]> = [];
  for (let index = 0; index < safeSegments; index += 1) {
    const angle = (2 * Math.PI * index) / safeSegments;
    ring.push([
      lon + Math.cos(angle) * deltaLon,
      lat + Math.sin(angle) * deltaLat,
    ]);
  }
  const closed: Array<[number, number]> = [...ring, ring[0]!];
  return { type: 'Polygon', coordinates: [closed] };
}

function regionCenter(region: RegionRecord | null): [number, number] | null {
  if (!region) return null;
  if (region.centroid) return [region.centroid.lon, region.centroid.lat];
  const bbox = region.bbox;
  if (bbox && bbox.length === 4) {
    return [(bbox[0]! + bbox[2]!) / 2, (bbox[1]! + bbox[3]!) / 2];
  }
  return null;
}

/** Deterministic small ring offset so co-located fallback markers (internal alerts, cases) separate. */
function offsetPoint(
  center: [number, number] | null,
  index: number,
  total: number,
  radius: number,
): GeoJsonGeometry | null {
  if (!center) return null;
  if (total <= 1) return pointGeometry(center[0], center[1]);
  const angle = (2 * Math.PI * index) / total;
  return pointGeometry(
    center[0] + Math.cos(angle) * radius,
    center[1] + Math.sin(angle) * radius,
  );
}

function formatIso(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

function warningFreshness(warning: OfficialWarning): string {
  if (warning.stale) return 'STALE';
  if (warning.partial) return 'PARTIAL';
  return 'FRESH';
}

function casePriority(caseRecord: MapCaseInput): string {
  const components = caseRecord.priority_components;
  if (!components || components.score_state === 'UNKNOWN') return 'UNKNOWN';
  const score = Number.isFinite(components.score)
    ? components.score.toFixed(1)
    : 'UNKNOWN';
  const confidence = Number.isFinite(components.confidence)
    ? `${Math.round(components.confidence * 100)}% confidence`
    : 'Confidence UNKNOWN';
  return `${score} · ${components.score_state} · ${confidence}`;
}

function caseTime(caseRecord: MapCaseInput): string {
  const computedAt = caseRecord.priority_components?.computed_at;
  if (computedAt) return `Score computed ${formatIso(computedAt)}`;
  if (caseRecord.created_at) return `Created ${formatIso(caseRecord.created_at)}`;
  return 'AGE UNKNOWN';
}

/**
 * A case's representative point (D-95), or `null` when the payload carries
 * none or the coordinates are unreadable. A `null` coordinate is never
 * replaced with a guessed location; the caller draws the labelled fallback.
 */
function casePointCenter(point: MapCaseInput['point']): [number, number] | null {
  if (!point) return null;
  const lon = Number(point.lon);
  const lat = Number(point.lat);
  if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
  if (lon < -180 || lon > 180 || lat < -90 || lat > 90) return null;
  return [lon, lat];
}

function isCurrentWarning(warning: OfficialWarning): boolean {
  return warning.status === 'ACTIVE' || warning.status === 'UPDATED';
}

function isDisasterOverlay(
  warning: Pick<OfficialWarning, 'category'>,
): boolean {
  return warning.category === 'DISASTER_OVERLAY';
}

/** Ring radius label shared by map popup, table and legend copy. */
const RING = `${APPROXIMATION_RING_RADIUS_KM} km`;

/**
 * Read a usable `[lon, lat]` from a provider point. A malformed point yields
 * `null`, so the caller keeps a labelled region-level marker instead of
 * inventing a location (or a ring somewhere convenient).
 */
function usablePointCenter(geometry: GeoJsonGeometry | null | undefined): [number, number] | null {
  if (!geometry || geometry.type !== 'Point') return null;
  const coordinates = geometry.coordinates as unknown;
  if (!Array.isArray(coordinates) || coordinates.length < 2) return null;
  const lon = Number(coordinates[0]);
  const lat = Number(coordinates[1]);
  if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
  return [lon, lat];
}

/**
 * A disaster-overlay row is context, never an official meteorological warning
 * (specs/07 §5.1, contract §3.3). An assigned overlay says so; an unassigned
 * one that merely intersects this region must not claim an assignment.
 */
function warningKind(
  warning: OfficialWarning,
  areaDrawn: boolean,
  zoneDrawn: boolean,
): string {
  if (isDisasterOverlay(warning)) {
    return warning.region_id
      ? 'Disaster overlay (assigned) · context'
      : 'Disaster overlay (intersects this region) · context';
  }
  if (zoneDrawn) return 'Official warning (approximate zone)';
  return areaDrawn ? 'Official warning area' : 'Official warning (AREA UNKNOWN)';
}

function warningNote(
  warning: OfficialWarning,
  areaDrawn: boolean,
  zoneDrawn: boolean,
  pointLocation: string | null,
  pointUnusable: boolean,
): string {
  // A provider point is a location, not an area: the zone ring around it is an
  // approximation and is never relabelled AREA UNKNOWN (contract §4.1).
  if (zoneDrawn) {
    return `Provider-reported point at ${
      pointLocation ?? 'coordinates UNKNOWN'
    } · approximate ${RING} zone ring around it, not an observed extent and not a provider polygon`;
  }
  const overlay = isDisasterOverlay(warning);
  const suffix = areaDrawn
    ? ''
    : ` · AREA UNKNOWN: region-level marker only; no polygon was invented${
        pointUnusable
          ? ' (the reported point coordinates could not be read)'
          : ''
      }`;
  if (overlay) {
    const scope = warning.region_id
      ? 'Disaster overlay (assigned)'
      : 'Disaster overlay (intersects this region)';
    return `${scope} · context only · ${warning.alert_type} · ${warning.status} — not an official meteorological warning and not counted in national coverage${suffix}`;
  }
  return `Official warning · ${warning.alert_type} · ${warning.status}${
    areaDrawn ? ' · provider area drawn as a zone' : ''
  }${suffix}`;
}

/**
 * Build the one feature list that feeds both the map and the table, so the
 * accessible alternative can never drift from the visible layers.
 *
 * Drawing model (D-75): official warning areas are zones; a provider point is
 * an approximate zone ring; an internal alert is an approximate zone ring
 * around the sampled location the rule evaluated; cases are points.
 */
export function buildMapFeatures(input: MapFeatureInput): MapFeature[] {
  const features: MapFeature[] = [];
  const center = regionCenter(input.region);

  if (input.warnings) {
    input.warnings.forEach((warning) => {
      const hasGeometry = isGeometry(warning.area_geojson);
      const isPoint = hasGeometry && warning.area_geojson?.type === 'Point';
      const pointCenter = isPoint ? usablePointCenter(warning.area_geojson) : null;
      // A provider area is drawn as a zone; a readable provider point becomes a
      // small labelled zone ring; anything else keeps the labelled
      // region-level AREA UNKNOWN marker rather than an invented location.
      // Geometry-less warnings share the documented region centroid/bbox
      // fallback and are presentation-grouped into one counted marker (D-100);
      // they are never spread on an offset ring that implies distinct places.
      const areaDrawn = hasGeometry && !isPoint;
      const zoneDrawn = isPoint && pointCenter !== null;
      const pointUnusable = isPoint && pointCenter === null;
      const pointLocation = zoneDrawn
        ? formatPointLocation({ type: 'Point', coordinates: pointCenter! })
        : null;
      const geometry = zoneDrawn
        ? approximationZonePolygon(pointCenter!)
        : areaDrawn
          ? warning.area_geojson
          : center
            ? pointGeometry(center[0], center[1])
            : null;
      const severityClass = classifySeverity(warning.severity);
      features.push({
        id: `warning-${warning.id}`,
        layer: 'officialWarnings',
        kind: warningKind(warning, areaDrawn, zoneDrawn),
        name: warning.headline,
        time: `Valid ${formatIso(warning.valid_from)} → ${
          warning.valid_to ? formatIso(warning.valid_to) : 'EXPIRY UNKNOWN'
        }`,
        severity: warning.severity ?? 'UNKNOWN',
        severityClass,
        source: `${warning.source}${
          warning.source_record_id ? ` · ${warning.source_record_id}` : ''
        }`,
        freshness: warningFreshness(warning),
        note: warningNote(
          warning,
          areaDrawn,
          zoneDrawn,
          pointLocation,
          pointUnusable,
        ),
        areaUnknown: !areaDrawn && !zoneDrawn,
        approxZone: zoneDrawn,
        zoneCenter: zoneDrawn ? (pointCenter ?? undefined) : undefined,
        zoneRadiusKm: zoneDrawn ? APPROXIMATION_RING_RADIUS_KM : undefined,
        isGlobalOverlay: false,
        alertId: warning.id,
        alertType: warning.alert_type,
        alertRegionId: warning.region_id ?? null,
        status: warning.status,
        description: warning.description ?? null,
        fetchedAt: warning.fetched_at,
        latestVersion: warning.latest_version,
        flags: {
          expiryUnknown: warning.expiry_unknown,
          stale: warning.stale,
          partial: warning.partial,
        },
        geometry,
      });
    });

    // D-100: warnings without usable provider geometry are presentation-
    // grouped onto one region-level marker. Carry the record count on each
    // member for the table/inspector; a lone record shows no group count.
    const areaUnknownWarnings = features.filter(
      (feature) =>
        feature.layer === 'officialWarnings' && feature.areaUnknown === true,
    );
    const drawableAreaUnknownGroup =
      areaUnknownWarnings.length >= 2 &&
      areaUnknownWarnings.every((feature) => feature.geometry !== null);
    if (drawableAreaUnknownGroup) {
      for (const feature of areaUnknownWarnings) {
        feature.groupSize = areaUnknownWarnings.length;
        feature.note = `${feature.note ?? ''} · one of ${
          areaUnknownWarnings.length
        } grouped on one region-level marker`;
      }
    }
  }

  if (input.overlayEvents) {
    input.overlayEvents.forEach((event) => {
      // An unplaced event is a count and a label, never a marker at a guessed
      // location (contract §3.2, §4.4).
      if (!isGeometry(event.area_geojson)) return;
      const isPoint = event.area_geojson?.type === 'Point';
      const pointCenter = isPoint ? usablePointCenter(event.area_geojson) : null;
      // An unreadable point is unplaced: a count, never an invented marker.
      if (isPoint && pointCenter === null) return;
      const severityClass = classifySeverity(event.severity);
      features.push({
        id: `overlay-${event.id}`,
        layer: 'officialWarnings',
        kind: 'Global disaster overlay (unassigned)',
        name: event.headline,
        time: `Valid ${formatIso(event.valid_from)} → ${
          event.valid_to ? formatIso(event.valid_to) : 'EXPIRY UNKNOWN'
        }`,
        severity: event.severity ?? 'UNKNOWN',
        severityClass,
        source: `${event.source}${
          event.source_record_id ? ` · ${event.source_record_id}` : ''
        }`,
        freshness: warningFreshness(event),
        note: isPoint
          ? `Not assigned to any operational region · approximate ${RING} zone ring around the reported point · context only, not an all-clear for this region`
          : 'Not assigned to any operational region · shown as a global overlay zone · context only, not an all-clear for this region',
        areaUnknown: false,
        approxZone: isPoint,
        zoneCenter: isPoint ? (pointCenter ?? undefined) : undefined,
        zoneRadiusKm: isPoint ? APPROXIMATION_RING_RADIUS_KM : undefined,
        isGlobalOverlay: true,
        alertId: event.id,
        alertType: event.alert_type,
        alertRegionId: event.region_id ?? null,
        status: event.status,
        description: event.description ?? null,
        fetchedAt: event.fetched_at,
        latestVersion: event.latest_version,
        flags: {
          expiryUnknown: event.expiry_unknown,
          stale: event.stale,
          partial: event.partial,
        },
        geometry: isPoint
          ? approximationZonePolygon(pointCenter!)
          : event.area_geojson,
      });
    });
  }

  if (input.alerts) {
    input.alerts.forEach((alert, index) => {
      // Coordinates come from the monitoring point the rule evaluated. The
      // point itself is never drawn — only an approximate zone around it. If
      // that point is not in the points payload, no coordinate is invented:
      // the alert becomes a labelled region-level marker and stays in the table.
      const point = input.points?.find((item) => item.id === alert.point_id);
      const sampledCenter: [number, number] | null =
        point && Number.isFinite(point.lon) && Number.isFinite(point.lat)
          ? [point.lon, point.lat]
          : null;
      const pointMissing = sampledCenter === null;
      const geometry = pointMissing
        ? offsetPoint(center, index, input.alerts?.length ?? 1, 0.3)
        : approximationZonePolygon(sampledCenter);
      const severityClass = classifySeverity(alert.severity);
      features.push({
        id: `alert-${alert.id}`,
        layer: 'internalAlerts',
        kind: pointMissing
          ? 'Internal alert (POINT UNKNOWN)'
          : 'Internal alert (approximate zone)',
        name: alert.headline,
        time: `Valid ${formatIso(alert.valid_from)} → ${
          alert.valid_to ? formatIso(alert.valid_to) : 'EXPIRY UNKNOWN'
        }`,
        severity: alert.severity ?? 'UNKNOWN',
        source: `${alert.provider}${
          alert.source_record_id ? ` · ${alert.source_record_id}` : ''
        }`,
        freshness: 'UNKNOWN',
        severityClass,
        note: `Internal rule alert · ${alert.alert_type} · ${alert.status} · rule ${
          alert.rule_id
        } v${alert.threshold_version}${
          pointMissing
            ? ` · point ${alert.point_name} ${
                point ? 'has no readable coordinates' : 'not in the points payload'
              }: region-level marker, coordinates UNKNOWN`
            : ` · approximate ${RING} zone around the sampled location ${alert.point_name}; the monitoring point is not drawn and no observed extent is claimed`
        }`,
        alertId: alert.id,
        alertType: alert.alert_type,
        approxZone: !pointMissing,
        zoneCenter: pointMissing ? undefined : sampledCenter!,
        zoneRadiusKm: pointMissing ? undefined : APPROXIMATION_RING_RADIUS_KM,
        pointId: alert.point_id,
        pointName: alert.point_name,
        status: alert.status,
        description: alert.description ?? null,
        ruleId: alert.rule_id,
        thresholdId: alert.threshold_id,
        thresholdVersion: alert.threshold_version,
        ruleFacts: alert.rule_facts,
        fetchedAt: alert.fetched_at,
        flags: {
          expiryUnknown: !alert.valid_to,
        },
        geometry,
      });
    });
  }

  if (input.cases) {
    // D-95: fallback positions are deterministic across the fallback subset, so
    // adding/removing pointed cases never shuffles the labelled offsets.
    const fallbackIds = input.cases
      .filter((caseRecord) => casePointCenter(caseRecord.point) === null)
      .map((caseRecord) => caseRecord.id);
    input.cases.forEach((caseRecord) => {
      features.push(
        buildCaseFeature(caseRecord, {
          center,
          historical: false,
          fallbackIndex: fallbackIds.indexOf(caseRecord.id),
          fallbackTotal: fallbackIds.length,
          casePointState: input.casePointState ?? 'LOADED',
        }),
      );
    });
  }

  if (input.historicalCases) {
    const activeIds = new Set((input.cases ?? []).map((row) => row.id));
    const rows = input.historicalCases.filter((row) => !activeIds.has(row.id));
    const fallbackIds = rows
      .filter((caseRecord) => casePointCenter(caseRecord.point) === null)
      .map((caseRecord) => caseRecord.id);
    rows.forEach((caseRecord) => {
      features.push(
        buildCaseFeature(caseRecord, {
          center,
          historical: true,
          fallbackIndex: fallbackIds.indexOf(caseRecord.id),
          fallbackTotal: fallbackIds.length,
          casePointState: input.casePointState ?? 'LOADED',
        }),
      );
    });
  }

  return features;
}

interface CaseFeatureOptions {
  center: [number, number] | null;
  historical: boolean;
  fallbackIndex: number;
  fallbackTotal: number;
  casePointState: 'LOADED' | 'LOADING' | 'FAILED';
}

/**
 * One case point feature shared by the active and historical layers (D-95
 * point-first placement with the explicitly labelled centroid fallback).
 * A terminal row can never be drawn as active: the caller passes the layer
 * through `options.historical`, and the id is de-duplicated by the caller.
 */
function buildCaseFeature(
  caseRecord: MapCaseInput,
  options: CaseFeatureOptions,
): MapFeature {
  const pointCenter = casePointCenter(caseRecord.point);
  const pointLocation = pointCenter
    ? formatPointLocation({ type: 'Point', coordinates: pointCenter })
    : null;
  const geometry = pointCenter
    ? pointGeometry(pointCenter[0], pointCenter[1])
    : offsetPoint(
        options.center,
        options.fallbackIndex,
        options.fallbackTotal,
        0.45,
      );
  const locationUnknown = pointCenter === null;
  const baseKind = options.historical
    ? 'Historical case — failed / closed'
    : 'Case';
  const kind = locationUnknown
    ? `${baseKind} · location UNKNOWN (centroid fallback)`
    : `${baseKind} · representative point`;
  const statusLabelText = statusLabel(caseRecord.status);
  const outcomeText = caseRecord.outcome ?? 'UNKNOWN';
  // Historical notes show the stored status verbatim (FAILED/CLOSED): a
  // humanised label here could blur the terminal state the record stores.
  const storedStatusText = caseRecord.status;
  const pointClause = pointCenter
    ? `representative point${caseRecord.point?.name ? ` ${caseRecord.point.name}` : ''}${
        pointLocation ? ` at ${pointLocation}` : ''
      }`
    : `LOCATION UNKNOWN — centroid fallback: the case payload carries no readable representative point${
        options.casePointState === 'FAILED'
          ? ' (the case-point read failed, so this is UNKNOWN, not "no point")'
          : options.casePointState === 'LOADING'
            ? ' (the case-point read is still loading, so the point state is UNKNOWN)'
            : ''
      }; the marker is a labelled deterministic offset near the region centroid, not a real case location`;
  const note = options.historical
    ? `Historical — failed / closed · stored status ${storedStatusText} · derived outcome ${outcomeText} · ${pointClause}. Never an active case.`
    : `Status ${statusLabelText} · ${pointClause}${
        caseRecord.human_severity_override
          ? ` · human override ${caseRecord.human_severity_override} (display only)`
          : ''
      }`;

  return {
    id: `case-${caseRecord.id}`,
    layer: options.historical ? 'historicalCases' : 'cases',
    kind,
    name: caseRecord.reference,
    time: caseTime(caseRecord),
    severity: caseRecord.priority_components?.severity_level ?? 'UNKNOWN',
    source: caseRecord.priority_components
      ? `Deterministic priority (${caseRecord.priority_components.weights_source}, v${caseRecord.priority_components.weights_version})`
      : 'Deterministic priority · UNKNOWN',
    freshness: 'UNKNOWN',
    priority: options.historical
      ? `Historical · ${outcomeText}`
      : casePriority(caseRecord),
    scoreState: caseRecord.priority_components?.score_state ?? 'UNKNOWN',
    note,
    caseId: caseRecord.id,
    status: caseRecord.status,
    locationUnknown,
    casePointName: pointCenter ? caseRecord.point?.name : undefined,
    geometry,
  };
}

/**
 * One GeoJSON feature for every AREA UNKNOWN warning record grouped onto the
 * shared region-level fallback point (D-100). The group is presentation only:
 * `member_ids` keeps every record traceable and the lead carries the colour and
 * popup used when any member is selected.
 */
function areaUnknownWarningGroup(
  members: readonly MapFeature[],
  lead: MapFeature,
  selectedFeatureId: string | null,
): GeoJsonFeature {
  const memberIds = members.map((feature) => feature.id);
  return {
    type: 'Feature',
    id: 'warning-group-area-unknown',
    properties: {
      id: 'warning-group-area-unknown',
      name: `${members.length} official warnings — AREA UNKNOWN`,
      kind: 'Official warning group (AREA UNKNOWN)',
      severity: lead.severity,
      freshness: lead.freshness,
      area_unknown: true,
      group_count: members.length,
      member_ids: memberIds,
      group_lead_id: lead.id,
      approx_zone: false,
      zone_radius_km: 0,
      is_global_overlay: false,
      severity_class: lead.severityClass ?? 'UNKNOWN',
      score_state: 'NONE',
      selected:
        selectedFeatureId !== null && memberIds.includes(selectedFeatureId),
    },
    geometry: members[0]!.geometry!,
  };
}

export function groupFeatureCollections(
  features: readonly MapFeature[],
  selectedFeatureId: string | null = null,
): FeatureCollections {
  const groups: Record<MapLayerId, GeoJsonFeature[]> = {
    officialWarnings: [],
    internalAlerts: [],
    cases: [],
    historicalCases: [],
  };

  // D-100 grouping is scoped to the warning layer and never touches global
  // overlay events, internal alerts or case points. Two or more geometry-less
  // warnings share the documented region centroid/bbox fallback (so their
  // geometry is identical); one stays an ordinary `warning-<id>` feature.
  const areaUnknownMembers = features.filter(
    (feature) =>
      feature.layer === 'officialWarnings' &&
      feature.areaUnknown === true &&
      feature.isGlobalOverlay !== true,
  );
  const groupedAreaUnknown =
    areaUnknownMembers.length >= 2 &&
    areaUnknownMembers.every((feature) => feature.geometry !== null);
  const groupLead = groupedAreaUnknown
    ? areaUnknownMembers.reduce((lead, candidate) =>
        SEVERITY_RANK[candidate.severityClass ?? 'UNKNOWN'] <
        SEVERITY_RANK[lead.severityClass ?? 'UNKNOWN']
          ? candidate
          : lead,
      )
    : null;
  const groupedIds = new Set(areaUnknownMembers.map((feature) => feature.id));

  for (const feature of features) {
    if (!feature.geometry) continue;
    if (groupedAreaUnknown && feature === areaUnknownMembers[0]) {
      groups.officialWarnings.push(
        areaUnknownWarningGroup(areaUnknownMembers, groupLead!, selectedFeatureId),
      );
      continue;
    }
    if (groupedAreaUnknown && groupedIds.has(feature.id)) continue;
    groups[feature.layer].push({
      type: 'Feature',
      id: feature.id,
      properties: {
        id: feature.id,
        name: feature.name,
        kind: feature.kind,
        severity: feature.severity,
        freshness: feature.freshness,
        area_unknown: feature.areaUnknown === true,
        approx_zone: feature.approxZone === true,
        zone_radius_km: feature.zoneRadiusKm ?? 0,
        is_global_overlay: feature.isGlobalOverlay === true,
        location_unknown: feature.locationUnknown === true,
        historical: feature.layer === 'historicalCases',
        severity_class: feature.severityClass ?? 'UNKNOWN',
        score_state: feature.scoreState ?? 'NONE',
        group_count: feature.groupSize ?? 1,
        selected: selectedFeatureId !== null && feature.id === selectedFeatureId,
      },
      geometry: feature.geometry,
    });
  }

  return {
    officialWarnings: {
      type: 'FeatureCollection',
      features: groups.officialWarnings,
    },
    internalAlerts: { type: 'FeatureCollection', features: groups.internalAlerts },
    cases: { type: 'FeatureCollection', features: groups.cases },
    historicalCases: {
      type: 'FeatureCollection',
      features: groups.historicalCases,
    },
  };
}

export function isWarningActive(warning: OfficialWarning): boolean {
  return isCurrentWarning(warning);
}
