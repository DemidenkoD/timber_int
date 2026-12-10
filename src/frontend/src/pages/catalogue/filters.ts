import type { CatalogueFilters, CitesAppendix, PresenceStatus } from './api';

export interface FilterDraft {
  q: string;
  cites_appendix: CitesAppendix | '';
  conservation_status: string;
  use: string;
  presence_status: PresenceStatus | '';
}

export const EMPTY_FILTERS: FilterDraft = {
  q: '',
  cites_appendix: '',
  conservation_status: '',
  use: '',
  presence_status: '',
};

export const PAGE_SIZE = 20;

export function toApiFilters(draft: FilterDraft, page: number): CatalogueFilters {
  return {
    q: draft.q,
    cites_appendix: draft.cites_appendix,
    conservation_status: draft.conservation_status,
    use: draft.use,
    presence_status: draft.presence_status,
    page,
    page_size: PAGE_SIZE,
  };
}
