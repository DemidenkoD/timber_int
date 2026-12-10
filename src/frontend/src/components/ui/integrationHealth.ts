import { createContext, useContext } from 'react';

/**
 * True while the shell is rendering the persistent integration-health strip
 * (`FreshnessStrip`) above the outlet. `PageHeader` suppresses its own health
 * badge then, so exactly one label is on screen (D-82). On screens without the
 * strip — the global reporting destination and `/admin` — the header renders
 * the badge instead, so those pages never lose the health label.
 */
export const IntegrationHealthStripContext = createContext(false);

export function useIntegrationHealthStripVisible(): boolean {
  return useContext(IntegrationHealthStripContext);
}
