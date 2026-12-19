/**
 * `/app/compare/` in the browser (Atlas design §11; trait-evidence plan step 4, #282). The e2e
 * build bakes PUBLIC_ATLAS_DATA_BASE_URL=http://127.0.0.1:4323/, the cross-origin fixture server
 * (design 2026-10-07 §C.3), so this is the test that would have caught the compare page baking
 * the site base: in production every artifact object lives in the bucket, not in dist/.
 *
 * Each panel is a full AtlasExplorer, so these tests wait for two globes. Desktop only: the
 * comparison logic does not depend on the viewport, and two software-WebGL globes are slow.
 */
import { expect, test, type Page, type Request } from '@playwright/test';

import { resolveDataUrl } from '../src/lib/data-url';
import {
  artifactTierKey,
  fetchedKeys,
  installAtlasBrowserFixture,
  readE2eCatalog,
  urlMatchesKey,
  type ArtifactTier,
} from './atlas-browser-fixture';

const DATA_BASE = 'http://127.0.0.1:4323/';
const LEFT = 'hbs-rs334';
const RIGHT = 'g6pd-deficiency';
const VERSION = 'v3/map-2026-08';
/** The analytics choice `src/lib/consent.ts` stores (#422). */
const CONSENT_KEY = 'genomeos-analytics-consent';
const READY_TIMEOUT = 90_000;

function recordRequests(page: Page): Request[] {
  const requests: Request[] = [];
  page.on('request', (request) => requests.push(request));
  return requests;
}

async function waitForBothPanels(page: Page): Promise<void> {
  for (const side of ['left', 'right'])
    await expect(
      page.locator(`#comparison-${side} [data-atlas-ready="true"]`),
    ).toBeVisible({ timeout: READY_TIMEOUT });
}

/** Each panel's query, as the page writes it to `?left=` and `?right=`. */
function panelQueries(page: Page): Record<'left' | 'right', URLSearchParams> {
  const params = new URL(page.url()).searchParams;
  return {
    left: new URLSearchParams(params.get('left') ?? ''),
    right: new URLSearchParams(params.get('right') ?? ''),
  };
}

function comparisonUrl(left: string, right: string): string {
  const query = (entity: string) =>
    new URLSearchParams({ entity, version: VERSION }).toString();
  return `/app/compare/?${new URLSearchParams({ left: query(left), right: query(right) })}`;
}

test.beforeEach(async ({ page }) => installAtlasBrowserFixture(page));
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' });
});

test.describe('map comparison', { tag: '@desktop-chromium' }, () => {
  test('loads both chosen maps from the baked artifact base, as one page', async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(180_000);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    // An explicit analytics opt-in, so a dataset open would be recorded if a panel sent one.
    await page.addInitScript(
      (key) => window.localStorage.setItem(key, 'granted'),
      CONSENT_KEY,
    );
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const requests = recordRequests(page);
    await page.goto('/app/compare/');

    // The same bases /app/ bakes (website/src/lib/atlas-page.ts), and nothing preloaded: the
    // page opens no dataset until both are chosen.
    const bases = await page
      .locator('#atlas-data-bases')
      .evaluate((element) => JSON.parse(element.textContent ?? 'null'));
    expect(bases).toEqual({ artifact: DATA_BASE, site: '/data/atlas/' });
    await expect(
      page.locator('link[rel="preconnect"][href="http://127.0.0.1:4323"]'),
    ).toHaveCount(1);
    await expect(page.locator('link[rel="preload"][as="fetch"]')).toHaveCount(
      0,
    );

    await page.getByLabel('Left map').selectOption(LEFT);
    await page.getByLabel('Right map').selectOption(RIGHT);
    await page.getByRole('button', { name: 'Compare maps' }).click();
    await waitForBothPanels(page);

    const catalog = readE2eCatalog();
    for (const id of [LEFT, RIGHT])
      for (const tier of ['grid', 'render', 'observations'] as ArtifactTier[]) {
        const url = resolveDataUrl(
          artifactTierKey(catalog, id, tier),
          DATA_BASE,
          page.url(),
        );
        const fetched = requests.filter((request) => request.url() === url);
        expect(fetched.length, `${id} ${tier} from ${url}`).toBeGreaterThan(0);
        expect((await fetched[0]!.response())?.status(), url).toBe(200);
      }
    // No artifact object from the site: dist/ no longer holds them in production.
    const siteData = `${new URL(baseURL!).origin}/data/atlas/`;
    const artifactKeys = fetchedKeys(catalog);
    const siteArtifacts = requests
      .map((request) => new URL(request.url()))
      .filter(
        (url) =>
          url.href.startsWith(siteData) &&
          artifactKeys.some((key) => urlMatchesKey(url, key)),
      )
      .map((url) => url.href);
    expect(siteArtifacts).toEqual([]);

    const queries = panelQueries(page);
    expect(queries.left.get('entity')).toBe(LEFT);
    expect(queries.right.get('entity')).toBe(RIGHT);
    expect(queries.left.get('version')).toBe(VERSION);
    expect(queries.right.get('version')).toBe(VERSION);

    // One page: one <main> and one <h1>, no panel linking to the page it is on, and no id
    // shared between the panels' controls.
    await expect(page.locator('main')).toHaveCount(1);
    await expect(page.locator('h1')).toHaveText([
      'Compare geographic evidence',
    ]);
    await expect(
      page.locator('.atlas-comparison-panels a[href$="/app/compare/"]'),
    ).toHaveCount(0);
    const duplicateIds = await page.evaluate(() => {
      const ids = [...document.querySelectorAll('[id]')].map(({ id }) => id);
      return ids.filter((id, index) => ids.indexOf(id) !== index);
    });
    expect(duplicateIds).toEqual([]);

    // The panels send no Atlas usage events (useAtlasAnalytics.ts).
    const atlasEvents = await page.evaluate(
      () =>
        (
          (window as unknown as { dataLayer?: IArguments[] }).dataLayer ?? []
        ).filter(
          (call) => call[0] === 'event' && String(call[1]).startsWith('atlas_'),
        ).length,
    );
    expect(atlasEvents).toBe(0);
    expect(errors).toEqual([]);
  });

  test('moving one camera moves the other and changes no scientific layer', async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto(comparisonUrl(LEFT, RIGHT));
    await waitForBothPanels(page);
    const before = panelQueries(page);

    await page
      .locator('#comparison-left')
      .getByRole('button', { name: 'Zoom in', exact: true })
      .click();
    await expect
      .poll(
        () => {
          const { left, right } = panelQueries(page);
          const height = Number(left.get('height'));
          return (
            height < Number(before.left.get('height')) &&
            Math.abs(height - Number(right.get('height'))) < 2
          );
        },
        { timeout: 30_000 },
      )
      .toBe(true);

    const after = panelQueries(page);
    for (const side of ['left', 'right'] as const)
      for (const key of ['entity', 'version', 'metric', 'layers'])
        expect(after[side].get(key), `${side} ${key}`).toBe(
          before[side].get(key),
        );
  });

  test('refuses an unavailable map and loads neither panel', async ({
    page,
  }) => {
    await page.goto(comparisonUrl('missing-map', RIGHT));
    await expect(page.getByRole('alert')).toContainText(
      'Requested map is unavailable: missing-map',
    );
    await expect(page.locator('[data-atlas-explorer]')).toHaveCount(0);
  });
});
