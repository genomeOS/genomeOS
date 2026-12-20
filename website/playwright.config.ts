import { defineConfig, devices } from '@playwright/test';

import {
  atlasDataServerArgs,
  playwrightPort,
  playwrightWorkers,
} from './tests/setup/playwright-env';

delete process.env.NO_COLOR;
process.env.NO_UPDATE_NOTIFIER = '1';

const port = playwrightPort();
const baseURL = `http://127.0.0.1:${port}`;
// The data server stays on 4323; a site port outside the CORS document's list is granted by the
// test-only --allow-origin (#411), so moving PLAYWRIGHT_PORT keeps the cross-origin specs working.
const dataServerArgs = atlasDataServerArgs(baseURL);

export default defineConfig({
  testDir: './tests',
  testMatch: [
    'site.spec.ts',
    'atlas-mobile.spec.ts',
    'atlas-cross-origin.spec.ts',
    // /app/compare/: both panels from the baked artifact base (#282, review of #432).
    'atlas-compare.spec.ts',
    // Physical terrain through a synthetic stand-in for World Terrain (#483).
    'atlas-terrain.spec.ts',
    // The data draped onto the synthetic terrain (#483).
    'atlas-drape.spec.ts',
    // The World Terrain budgets, asserted (#483). Here, not in playwright.performance.config.ts,
    // which asserts a production build: they need the e2e build's synthetic terrain.
    'atlas-terrain-performance.spec.ts',
    // A hover over the globe makes no GPU pick (#483).
    'atlas-hover.spec.ts',
    // No country label draws through the Earth (owner report 2026-11-16).
    'atlas-far-labels.spec.ts',
    'analytics.spec.ts',
    // The site redesign's per-page and cross-page suites (#454, spec §9; round 2 spec §11.2: every
    // marketing-*.spec.ts, so a page's split spec files run without a config change). The
    // marketing performance budgets run under playwright.performance.config.ts instead, which
    // never matches marketing-performance here (it needs the deployed build).
    /marketing-(?!performance)[a-z0-9-]+\.spec\.ts$/,
    // The astronaut kit and the scene timeline on /kit/ (e2e build only, round 2 spec §3.4).
    'kit.spec.ts',
    'word-budget.spec.ts',
    'figures.spec.ts',
    'motion.spec.ts',
    'redirect.spec.ts',
    // The slimmed brand SVGs against the owner's artwork (#454 ruling 12).
    'brand-pixels.spec.ts',
    // The pinned DuckDB-WASM reading the data store by range (data platform step 1.13).
    'browser-sql.spec.ts',
  ],
  fullyParallel: false,
  workers: playwrightWorkers(),
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  // CI renders the Cesium globe through software WebGL, where a full /app/ load
  // alone can take ~30 s; locally the default 30 s budget still applies.
  timeout: process.env.CI ? 90_000 : 30_000,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL,
    // The e2e build loads analytics (#422), whose cookie control opens by itself as an opt-in
    // prompt in the opt-in regions' time zones (src/lib/consent-policy.mjs). UTC keeps it
    // collapsed whatever the host's zone; tests/analytics.spec.ts sets the zones it needs.
    timezoneId: 'UTC',
    trace: 'on-first-retry',
  },
  // A describe tagged with one project's name is filtered out of the other at
  // collection time. A runtime skip would still occupy a slot under --shard.
  projects: [
    {
      name: 'desktop-chromium',
      grepInvert: /@mobile-chromium\b/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'mobile-chromium',
      grepInvert: /@desktop-chromium\b/,
      use: { ...devices['Pixel 7'] },
    },
  ],
  webServer: [
    {
      // package.json `serve:test` is the one definition of the test server; it reads the port.
      command: 'npm run serve:test',
      env: { PLAYWRIGHT_PORT: String(port) },
      url: `${baseURL}/`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      // The artifact base of the e2e build (design 2026-10-07 §C.3): the committed
      // fixture tree, served cross-origin with gzip and the bucket's CORS policy.
      command:
        dataServerArgs.length === 0
          ? 'npm run serve:atlas-data'
          : `npm run serve:atlas-data -- ${dataServerArgs.join(' ')}`,
      url: 'http://127.0.0.1:4323/catalog.json',
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      // The data store browser SQL reads (Atlas data platform design 2026-10-18 §3.1, step
      // 1.13): the committed fixture release, with GCS's range and CORS behaviour and a request
      // log (scripts/serve-data-store.mjs).
      command: 'npm run serve:data-store',
      url: 'http://127.0.0.1:4324/manifests/2000-01-01.json',
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
