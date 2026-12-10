/**
 * Deterministic priority scoring vocabulary and the weights read.
 *
 * Split out of the former `lib/api.ts` monolith (T1-83); re-exported unchanged
 * from `lib/api.ts`. `cases.ts` imports the type only, so there is no runtime
 * cycle between the two modules.
 */

import type { Mode } from './contract';
import { request } from './http';

export type ScoreComponentKey =
  | 'SEVERITY'
  | 'URGENCY'
  | 'STOCK_GAP'
  | 'FRESHNESS';

export interface PriorityComponentInput {
  source_field: string;
  source_entity_type: 'WEATHER_ALERT' | 'STOCKPILE' | null;
  source_entity_id: string | null;
  raw: string | null;
  numeric: number | null;
  /** `RATIO` for the stock-gap component's unclamped `to_acquire / desired`. */
  unit: 'LABEL' | 'RATIO' | 'HOURS' | null;
}

export interface PriorityComponent {
  key: ScoreComponentKey;
  weight: number;
  input_present: boolean;
  normalised: number | null;
  input: PriorityComponentInput;
  reason_code: string | null;
  note?: string | null;
}

export interface MissingPriorityInput {
  component: ScoreComponentKey;
  reason_code: string;
  detail?: string;
}

export interface PriorityWeights {
  severity: number;
  urgency: number;
  /** The stock-gap slot; same default weight (0.250) as the retired v0.2 slot. */
  stock_gap: number;
  freshness: number;
  sum: number;
}

export type ScoreState = 'COMPUTED' | 'PARTIAL' | 'UNKNOWN';

export interface PriorityComponents {
  /** Frozen v0.3 formula; stored `priority-v1` blobs are reset to unscored. */
  formula_version: 'priority-v2';
  weights_version: number;
  weights_source: 'TABLE' | 'DEFAULT_CONSTANT';
  computed_at: string;
  score_state: ScoreState;
  components: PriorityComponent[];
  weights: PriorityWeights;
  weighted_total: number;
  score: number;
  confidence: number;
  severity_level: 'LOW' | 'MEDIUM' | 'HIGH' | 'EXTREME' | null;
  severity_label: string | null;
  source_alert_id: string | null;
  source_alert_relationship: string | null;
  source_stockpile_id: string | null;
  missing_inputs: MissingPriorityInput[];
  rationale: string;
}

export interface PriorityWeightsVersion {
  id: string;
  mode: Mode;
  version: number;
  weights: PriorityWeights;
  effective_from: string;
  created_by: string | null;
  created_at: string;
  note: string | null;
  active: boolean;
}

export interface PriorityWeightsState {
  mode: Mode;
  active: PriorityWeightsVersion | null;
  versions: PriorityWeightsVersion[];
  default_weights: PriorityWeights;
}

/** GET /admin/priority-weights — active version, history and in-code default. */
export function getPriorityWeights(
  mode: Mode = 'LIVE',
): Promise<PriorityWeightsState> {
  return request<PriorityWeightsState>(
    `/admin/priority-weights?mode=${encodeURIComponent(mode)}`,
  );
}
