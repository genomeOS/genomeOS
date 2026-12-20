import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import { artifactDataBaseFrom } from '../src/lib/data-url';

const websiteRoot = path.resolve(import.meta.dirname, '..');
const repositoryRoot = path.resolve(websiteRoot, '..');
const read = (relative: string): string =>
  readFileSync(path.join(repositoryRoot, relative), 'utf8');
const appPage = read('website/src/pages/app.astro');
const comparePage = read('website/src/pages/app/compare.astro');
const pageHelper = read('website/src/lib/atlas-page.ts');
const pageHead = read('website/src/components/AtlasPageHead.astro');
const environmentExample = read('.env.example');
const buildSetup = read('website/tests/setup/build.ts');
const pagesWorkflow = read('.github/workflows/pages.yml');
const packageScripts = (
  JSON.parse(read('website/package.json')) as {
    scripts: Record<string, string>;
  }
).scripts;

const BUCKET_BASE = 'https://storage.googleapis.com/example-bucket/atlas/web/';
// An env read of the variable, in any of the spellings Vite and Node accept.
const ENV_READ =
  /\b(?:import\.meta|process)\.env(?:\.PUBLIC_ATLAS_DATA_BASE_URL\b|\[\s*['"`]PUBLIC_ATLAS_DATA_BASE_URL['"`]\s*\])/g;

/** website/src files (relative, POSIX) whose text names PUBLIC_ATLAS_DATA_BASE_URL at all. */
function sourceFilesNamingTheVariable(): string[] {
  const sourceRoot = path.join(websiteRoot, 'src');
  return readdirSync(sourceRoot, { encoding: 'utf8', recursive: true })
    .filter((relative) => /\.(?:astro|[cm]?[jt]sx?)$/.test(relative))
    .filter((relative) =>
      readFileSync(path.join(sourceRoot, relative), 'utf8').includes(
        'PUBLIC_ATLAS_DATA_BASE_URL',
      ),
    )
    .map((relative) => relative.split(path.sep).join('/'))
    .sort();
}

function dataBasesIn(html: string): { artifact: string; site: string } {
  const match =
    /<script[^>]*\bid="atlas-data-bases"[^>]*>([^<]*)<\/script>/.exec(html);
  expect(match, '#atlas-data-bases').not.toBeNull();
  return JSON.parse(match![1]!) as { artifact: string; site: string };
}

/** An Atlas island's `props` attribute, HTML-unescaped and parsed. */
function islandProps(
  html: string,
  component: 'AtlasComparison' | 'AtlasExplorer',
): Record<string, unknown> {
  const island = new RegExp(
    `<astro-island[^>]*component-url="[^"]*${component}[^"]*"[^>]*>`,
  ).exec(html);
  expect(island, `${component} island`).not.toBeNull();
  const props = /\sprops="([^"]*)"/.exec(island![0]);
  expect(props, `${component} island props`).not.toBeNull();
  return JSON.parse(
    props![1]!
      .replaceAll('&quot;', '"')
      .replaceAll('&#39;', "'")
      .replaceAll('&lt;', '<')
      .replaceAll('&gt;', '>')
      .replaceAll('&amp;', '&'),
  ) as Record<string, unknown>;
}

/** One job's text, from its key up to the next job's key (`[\w-]` so `e2e:` ends `validate`). */
function job(name: string): string {
  const start = pagesWorkflow.indexOf(`\n  ${name}:\n`);
  expect(start, `job ${name}`).toBeGreaterThan(-1);
  const rest = pagesWorkflow.slice(start + 1);
  const next = rest.search(/\n {2}[a-z][\w-]*:\n/);
  return next < 0 ? rest : rest.slice(0, next);
}

/** The built `/app/` and `/app/compare/` pages. */
function astroBuild(base: string): { app: string; compare: string } {
  const outDir = mkdtempSync(path.join(tmpdir(), 'atlas-base-'));
  const environment: NodeJS.ProcessEnv = {
    ...process.env,
    ASTRO_TELEMETRY_DISABLED: '1',
    OUT_DIR: outDir,
    PUBLIC_ATLAS_DATA_BASE_URL: base,
    // tests/setup/build.ts pins this too: a shell export of the e2e stall override must not fail
    // these production-shaped builds with an unrelated error.
    PUBLIC_ATLAS_REQUEST_STALL_MS: '',
  };
  delete environment.ATLAS_CATALOG_PATH;
  try {
    execFileSync(
      path.join(
        websiteRoot,
        'node_modules',
        '.bin',
        process.platform === 'win32' ? 'astro.cmd' : 'astro',
      ),
      ['build'],
      { cwd: websiteRoot, env: environment, stdio: 'pipe' },
    );
    return {
      app: readFileSync(path.join(outDir, 'app', 'index.html'), 'utf8'),
      compare: readFileSync(
        path.join(outDir, 'app', 'compare', 'index.html'),
        'utf8',
      ),
    };
  } finally {
    rmSync(outDir, { force: true, recursive: true });
  }
}

describe('Atlas artifact data base wiring', () => {
  it('reads PUBLIC_ATLAS_DATA_BASE_URL only at the build boundary', () => {
    // lib/atlas-page.ts is the one reader, and it reads the variable once, straight into
    // artifactDataBaseFrom. Vite inlines PUBLIC_* reads into client bundles too, so a read
    // anywhere else would ship an unvalidated base; client code gets the validated base from
    // the island props and #atlas-data-bases instead. data-url.ts names the variable only in
    // the resolver's docs and errors, and reads no env at all.
    expect(sourceFilesNamingTheVariable()).toEqual([
      'lib/atlas-page.ts',
      'lib/data-url.ts',
    ]);
    expect(pageHelper.match(ENV_READ)).toEqual([
      'import.meta.env.PUBLIC_ATLAS_DATA_BASE_URL',
    ]);
    expect(pageHelper).toMatch(
      /artifactDataBaseFrom\(\s*import\.meta\.env\.PUBLIC_ATLAS_DATA_BASE_URL,\s*siteDataBase,?\s*\)/,
    );
    expect(read('website/src/lib/data-url.ts')).not.toMatch(
      /\b(?:import\.meta|process)\.env\b/,
    );
    expect(pageHelper).toContain("ATLAS_DATA_BASES_ID = 'atlas-data-bases'");
    expect(pageHead).toContain('id={ATLAS_DATA_BASES_ID}');
    expect(environmentExample).toMatch(/^PUBLIC_ATLAS_DATA_BASE_URL=$/m);
    expect(buildSetup).toContain("PUBLIC_ATLAS_DATA_BASE_URL: ''");
    expect(`${appPage}\n${environmentExample}\n${buildSetup}`).not.toMatch(
      /ATLAS_DATA_ORIGIN/,
    );
  });

  it('escapes the bases element with the shared inline-JSON escape', () => {
    expect(pageHelper).toMatch(
      /dataBasesJson: escapeInlineJson\(\s*JSON\.stringify\(/,
    );
    // No hand-rolled copy of escapeInlineJson's "<" rule in the helper or a page.
    for (const source of [pageHelper, pageHead, appPage, comparePage])
      expect(source).not.toContain('\\u003c');
  });

  // The review of #432: /app/compare/ once set its own bases and baked the site base, so in
  // production both panels fetched grids and surfaces that dist/ no longer holds.
  it('gives every Atlas page its bases from the one helper', () => {
    for (const page of [appPage, comparePage]) {
      expect(page).toMatch(/const atlas = atlasPageData\(\);/);
      expect(page).toMatch(/<AtlasPageHead slot="head" data=\{atlas\}/);
      expect(page).toContain('artifactDataBase={atlas.artifactDataBase}');
      expect(page).toContain('siteDataBase={atlas.siteDataBase}');
      expect(page).not.toMatch(/sitePath\(\s*['"]\/data\/atlas\/['"]/);
      expect(page).not.toMatch(
        /\b(?:import\.meta|process)\.env\.(?!CESIUM_TOKEN)/,
      );
    }
    // The helper runs every build-flag check, so neither page can skip one.
    for (const check of [
      'assertDataBase(siteDataBase)',
      'loadPageCatalog(process.env.ATLAS_CATALOG_PATH)',
      'assertRequestStallOverride(',
      'assertE2eHooks(',
    ])
      expect(pageHelper).toContain(check);
  });

  it('builds the browser contracts against the cross-origin fixture data', () => {
    // Data platform step 1.13: and the browser SQL panel against the local data store.
    expect(packageScripts['test:e2e']).toBe(
      'PUBLIC_ATLAS_DATA_BASE_URL=http://127.0.0.1:4323/ PUBLIC_DATA_STORE_BASE_URL=http://127.0.0.1:4324/ PUBLIC_GA_MEASUREMENT_ID=G-TEST123 npm run build:e2e && playwright test',
    );
    expect(packageScripts['serve:atlas-data']).toBe(
      'node scripts/serve-atlas-data.mjs --root tests/fixtures/atlas/e2e',
    );
  });
});

describe('artifactDataBaseFrom', () => {
  it('falls back to the site base when unset or empty', () => {
    expect(artifactDataBaseFrom(undefined, '/data/atlas/')).toBe(
      '/data/atlas/',
    );
    expect(artifactDataBaseFrom('', '/genomeOS/data/atlas/')).toBe(
      '/genomeOS/data/atlas/',
    );
  });

  it('accepts the bucket base and the local fixture origin', () => {
    expect(artifactDataBaseFrom(BUCKET_BASE, '/data/atlas/')).toBe(BUCKET_BASE);
    expect(artifactDataBaseFrom('http://127.0.0.1:4323/', '/data/atlas/')).toBe(
      'http://127.0.0.1:4323/',
    );
  });

  it.each([
    BUCKET_BASE.slice(0, -1),
    '/data/atlas/',
    '//cdn.example.org/atlas/web/',
    'http://example.org/atlas/web/',
    'ftp://example.org/atlas/web/',
    ' ',
  ])('refuses %j', (value) => {
    expect(() => artifactDataBaseFrom(value, '/data/atlas/')).toThrow(
      /PUBLIC_ATLAS_DATA_BASE_URL/,
    );
  });
});

describe('production-shaped builds', () => {
  it('bake an absolute artifact base while site data stays same-origin', () => {
    const { app, compare } = astroBuild(BUCKET_BASE);
    for (const [html, island] of [
      [app, 'AtlasExplorer'],
      [compare, 'AtlasComparison'],
    ] as const) {
      expect(dataBasesIn(html)).toEqual({
        artifact: BUCKET_BASE,
        site: '/data/atlas/',
      });
      // The provider (and /app/'s head script) read the same base from the inline catalog element.
      expect(html).toContain(`data-artifact-data-base="${BUCKET_BASE}"`);
      expect(html).toContain(
        `<link rel="preconnect" href="https://storage.googleapis.com" crossorigin="anonymous">`,
      );
      // Astro serialises each island prop as [type, value]; type 0 is a plain JSON value. Pin
      // both bases by name so swapped props fail.
      expect(islandProps(html, island)).toMatchObject({
        artifactDataBase: [0, BUCKET_BASE],
        siteDataBase: [0, '/data/atlas/'],
      });
    }
  }, 240_000);

  it('fail loudly on a base without its trailing slash', () => {
    let failure: unknown = null;
    try {
      astroBuild(BUCKET_BASE.slice(0, -1));
    } catch (error) {
      failure = error;
    }
    expect(failure, 'the build must fail').not.toBeNull();
    const output = failure as { stdout?: Buffer; stderr?: Buffer };
    expect(`${output.stdout ?? ''}${output.stderr ?? ''}`).toContain(
      'PUBLIC_ATLAS_DATA_BASE_URL',
    );
  }, 240_000);
});

describe('pages workflow', () => {
  it('sets the production base from the repository variable in the build job only', () => {
    const line = 'PUBLIC_ATLAS_DATA_BASE_URL: ${{ vars.ATLAS_DATA_BASE_URL }}';
    expect(pagesWorkflow.split(line)).toHaveLength(2);
    expect(job('build')).toContain(line);
    expect(pagesWorkflow).not.toMatch(/ATLAS_DATA_ORIGIN/);
  });

  it('gates validate (same-repository runs) and the production build on the published data', () => {
    expect(job('validate')).toContain(
      'python ../scripts/check_atlas_web_data.py --catalog public/data/atlas/catalog.json',
    );
    expect(job('validate')).toContain(
      'github.event.pull_request.head.repo.full_name == github.repository',
    );
    const build = job('build');
    expect(build).toContain(
      'python ../scripts/check_atlas_web_data.py --production',
    );
    expect(build.indexOf('check_atlas_web_data.py')).toBeLessThan(
      build.indexOf('upload-pages-artifact'),
    );
  });

  it('refuses a production build without the variable or with a test catalog', () => {
    const build = job('build');
    expect(build).toContain('if [ -z "$PUBLIC_ATLAS_DATA_BASE_URL" ]; then');
    expect(build).toContain('if [ -n "${ATLAS_CATALOG_PATH:-}" ]; then');
    expect(
      build.indexOf('Refuse a production build without published Atlas data'),
    ).toBeLessThan(build.indexOf('Build production site'));
  });

  it('no longer encodes Atlas data in CI', () => {
    expect(pagesWorkflow).not.toContain('encode_atlas_web.py');
    expect(pagesWorkflow).not.toContain(
      'git diff --exit-code website/public/data/atlas/catalog.json',
    );
  });
});
