import os from 'node:os';
import path from 'node:path';
import { defineConfig, devices } from '@playwright/test';

/**
 * T1-20a end-to-end pre-flight.
 *
 * These specs run against the real local Compose stack (`./app.sh start`):
 * the production frontend build in `src/frontend/dist` is served with a
 * same-origin `/api/v1` proxy to the FastAPI container. No provider is called
 * from the browser and no API response is mocked except where a spec documents
 * an explicit UI-role fixture (see `role-shell.spec.ts`).
 *
 * Required for the authenticated flows: the gitignored root `users.local`
 * (D-106; template `users.local.example`) — the `admin` row is the seeded
 * operator. `USERS_SEED_FILE` overrides the path. `E2E_ADMIN_USERNAME` /
 * `E2E_ADMIN_PASSWORD` win when both are set, so CI can inject the operator.
 *
 * Optional:
 *   E2E_BASE_URL     reuse an already running server instead of the local one
 *   E2E_API_TARGET   API origin for the proxy (default http://127.0.0.1:8000)
 *   E2E_REPORT_DIR   HTML/JSON report directory (default OS temp)
 *   E2E_MUTATE=1     also run the deliberately mutating workflow spec
 */
const frontendDir = path.resolve(__dirname, '../../src/frontend');
const reportDir =
  process.env.E2E_REPORT_DIR ?? path.join(os.tmpdir(), 'timber-e2e-reports');
const externalServer = process.env.E2E_BASE_URL;
const baseURL = externalServer ?? 'http://127.0.0.1:4173';

export default defineConfig({
  testDir: __dirname,
  outputDir: path.join(reportDir, 'test-results'),
  testMatch: '*.spec.ts',
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: [
    ['list'],
    ['html', { outputFolder: path.join(reportDir, 'html'), open: 'never' }],
    ['json', { outputFile: path.join(reportDir, 'playwright-report.json') }],
  ],
  timeout: 60_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  webServer: externalServer
    ? undefined
    : {
        command: 'npm run build && node ../../tests/e2e/serve-dist.mjs',
        cwd: frontendDir,
        url: `${baseURL}/login`,
        reuseExistingServer: false,
        timeout: 180_000,
        env: { E2E_API_TARGET: process.env.E2E_API_TARGET ?? 'http://127.0.0.1:8000' },
      },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
});
