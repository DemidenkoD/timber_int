import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { MapFeature } from '@/map/features';
import {
  FeatureInspector,
  type CaseInspectorRecord,
} from '@/map/components/FeatureInspector';

function areaUnknownFeature(overrides: Partial<MapFeature> = {}): MapFeature {
  return {
    id: 'warning-null-a',
    layer: 'officialWarnings',
    kind: 'Official warning (AREA UNKNOWN)',
    name: 'Flood warning without area geometry',
    time: 'Valid 2026-12-06 00:00 UTC → EXPIRY UNKNOWN',
    severity: 'Severe',
    severityClass: 'HIGH',
    source: 'INMET · INMET-1',
    freshness: 'FRESH',
    areaUnknown: true,
    note: 'Official warning · Flood · ACTIVE · AREA UNKNOWN: region-level marker only; no polygon was invented',
    alertId: 'warning-1',
    status: 'ACTIVE',
    flags: { expiryUnknown: true },
    geometry: { type: 'Point', coordinates: [-65, -5] },
    ...overrides,
  };
}

function renderInspector(
  feature: MapFeature,
  caseRecord: CaseInspectorRecord | null = null,
) {
  render(
    <MemoryRouter
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <FeatureInspector
        feature={feature}
        regionCode="SAM-AMZ"
        timeLabel="now"
        linkedForecast={null}
        caseRecord={caseRecord}
        canWrite
        canOpenCase
        following={false}
        followNotice={null}
        onCenter={vi.fn()}
        onToggleFollow={vi.fn()}
        onOpenCase={vi.fn()}
        onClose={vi.fn()}
      />
    </MemoryRouter>,
  );
}

describe('FeatureInspector AREA UNKNOWN honesty', () => {
  it('says a grouped record is one of N on the labelled region-level marker', () => {
    renderInspector(areaUnknownFeature({ groupSize: 3 }));

    expect(
      screen.getByText(
        'AREA UNKNOWN — one of 3 official warnings grouped on the labelled region-level marker; no polygon was invented.',
      ),
    ).toBeVisible();
  });

  it('keeps the single-record wording when the record is not grouped', () => {
    renderInspector(areaUnknownFeature());

    expect(
      screen.getByText(
        'AREA UNKNOWN — labelled region-level marker; no polygon was invented.',
      ),
    ).toBeVisible();
  });
});

const CASE_FALLBACK: MapFeature = {
  id: 'case-1',
  layer: 'cases',
  kind: 'Case · location UNKNOWN (centroid fallback)',
  name: 'AMZ-MAH-0001',
  time: 'AGE UNKNOWN',
  severity: 'UNKNOWN',
  source: 'Deterministic priority · UNKNOWN',
  freshness: 'UNKNOWN',
  priority: 'UNKNOWN',
  caseId: '1',
  status: 'OPEN',
  locationUnknown: true,
  note: 'Status OPEN · LOCATION UNKNOWN — centroid fallback',
  geometry: { type: 'Point', coordinates: [-65, -5] },
};

describe('FeatureInspector case location honesty (D-95/D-96)', () => {
  it('states LOCATION UNKNOWN — centroid fallback in the case popup', () => {
    renderInspector(CASE_FALLBACK);

    expect(
      screen.getByText(/LOCATION UNKNOWN — centroid fallback/),
    ).toBeVisible();
    expect(screen.getByRole('link', { name: 'View case' })).toHaveAttribute(
      'href',
      '/r/SAM-AMZ/cases/1',
    );
  });

  it('names the representative point when the payload carries one', () => {
    renderInspector({
      ...CASE_FALLBACK,
      kind: 'Case · representative point',
      locationUnknown: false,
      casePointName: 'Manaus yard',
      geometry: { type: 'Point', coordinates: [-60, -3.1] },
    });

    expect(
      screen.getByText(/Representative point Manaus yard at 3.100°S, 60.000°W/),
    ).toBeVisible();
    expect(screen.queryByText(/LOCATION UNKNOWN/)).not.toBeInTheDocument();
  });

  it('labels a historical record with its stored status and derived outcome', () => {
    renderInspector(
      {
        ...CASE_FALLBACK,
        layer: 'historicalCases',
        kind: 'Historical case — failed / closed · location UNKNOWN (centroid fallback)',
      },
      {
        title: 'AMZ-MAH-0009',
        status: 'CLOSED',
        outcome: 'SUCCESS',
        priority_score: 42.5,
      },
    );

    expect(
      screen.getByText('Historical — failed / closed'),
    ).toBeVisible();
    expect(
      screen.getByText(/Historical record — stored status/),
    ).toHaveTextContent(/CLOSED/);
    expect(
      screen.getByText(/Historical record — stored status/),
    ).toHaveTextContent(/SUCCESS/);
    expect(
      screen.getByText(/not an active case and it is not in the active-case counts/),
    ).toBeVisible();
    expect(screen.getByText('AMZ-MAH-0009')).toBeVisible();
  });
});
