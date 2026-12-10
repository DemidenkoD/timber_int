import { describe, expect, it } from 'vitest';
import {
  conservativeWarningsState,
  integrationHealthLabel,
  type ProviderRow,
  type ProviderRowKey,
  type RowState,
} from '@/components/layout/freshness';

function row(key: ProviderRowKey, state: RowState): ProviderRow {
  const name =
    key === 'forecast'
      ? 'Open-Meteo forecast'
      : key === 'overlay'
        ? 'OpenWeatherMap overlay'
        : 'Official warnings';
  return { key, name, state, detail: '' };
}

const all = (state: RowState) => [
  row('forecast', state),
  row('overlay', state),
  row('warnings', state),
];

describe('conservativeWarningsState (D-83)', () => {
  it('turns a FRESH warning feed with declared gaps into PARTIAL', () => {
    expect(conservativeWarningsState('FRESH', 3)).toBe('PARTIAL');
  });

  it('leaves a FRESH feed with no declared gaps unchanged', () => {
    expect(conservativeWarningsState('FRESH', 0)).toBe('FRESH');
  });

  it('never downgrades FAILED, UNKNOWN or STALE', () => {
    expect(conservativeWarningsState('FAILED', 4)).toBe('FAILED');
    expect(conservativeWarningsState('UNKNOWN', 4)).toBe('UNKNOWN');
    expect(conservativeWarningsState('STALE', 4)).toBe('STALE');
  });
});

describe('integrationHealthLabel (D-82)', () => {
  it('reads Actual only when the aggregate is FRESH', () => {
    expect(integrationHealthLabel('FRESH', all('FRESH'))).toBe('Actual');
  });

  it('names the UNKNOWN provider among FRESH ones', () => {
    expect(
      integrationHealthLabel('PARTIAL', [
        row('forecast', 'FRESH'),
        row('overlay', 'UNKNOWN'),
        row('warnings', 'FRESH'),
      ]),
    ).toBe('PARTIAL · overlay');
  });

  it('names a FAILED provider on the surface', () => {
    expect(
      integrationHealthLabel('ERROR', [
        row('forecast', 'FRESH'),
        row('overlay', 'FRESH'),
        row('warnings', 'FAILED'),
      ]),
    ).toBe('ERROR · warnings');
  });

  it('keeps an all-unknown aggregate as the bare UNKNOWN', () => {
    expect(integrationHealthLabel('UNKNOWN', all('UNKNOWN'))).toBe('UNKNOWN');
  });

  it('names every degraded provider, in provider order, without duplicates', () => {
    expect(
      integrationHealthLabel('ERROR', [
        row('forecast', 'PARTIAL'),
        row('overlay', 'FAILED'),
        row('warnings', 'FAILED'),
      ]),
    ).toBe('ERROR · forecast, overlay, warnings');
  });

  it('uses the LOADING badge word for a loading aggregate', () => {
    expect(integrationHealthLabel('LOADING', [])).toBe('LOADING');
  });
});
