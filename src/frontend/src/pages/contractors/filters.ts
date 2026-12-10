import type { ApprovalStatus } from '@/pages/contractors/api';

export interface FilterDraft {
  status: ApprovalStatus | '';
  capability: string;
  language: string;
  q: string;
}

export const EMPTY_FILTERS: FilterDraft = {
  status: '',
  capability: '',
  language: '',
  q: '',
};
