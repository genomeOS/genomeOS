/**
 * Build-time data for every page that mounts the Atlas, `/app/` and `/app/compare/`: the two data
 * bases, the `#atlas-data-bases` element's JSON, the inline catalog and the build-flag checks
 * (fast-load design §B.4 and §B.6.1; GCS design 2026-10-07 §C.1.4; #453).
 *
 * The artifact base is PUBLIC_ATLAS_DATA_BASE_URL, or the same-origin site base when it is unset;
 * site data (Natural Earth context, external caches) is always same-origin. This module is the one
 * reader of that variable. It is Node-only, imported by page frontmatter and never by client code:
 * Vite inlines a PUBLIC_* read into any client bundle that reaches it, so client code gets the
 * validated bases from the island props and `#atlas-data-bases` instead.
 */

import { escapeInlineJson } from '../atlas/inline-catalog';
import {
  assertE2eHooks,
  assertRequestStallOverride,
  loadPageCatalog,
} from './catalog-build';
import {
  dataStoreBaseFrom,
  latestDataStoreCatalog,
  type DataStoreCatalogRef,
} from './data-store-release';
import { artifactDataBaseFrom, assertDataBase, dataOrigin } from './data-url';
import { sitePath } from './paths';

/** The id of the element `scripts/check_atlas_web_data.py --production` reads the bases from. */
export const ATLAS_DATA_BASES_ID = 'atlas-data-bases';

export interface AtlasPageData {
  /** Same-origin site data, always `sitePath('/data/atlas/')`. */
  siteDataBase: string;
  /** The per-dataset objects: the bucket base in production. */
  artifactDataBase: string;
  /** `#atlas-data-bases`, read by the deploy gate and the test harnesses. Escaped for a <script>. */
  dataBasesJson: string;
  /** The strict-schema catalog this build inlines, escaped for a <script>. */
  catalogJson: string;
  /** The origin a `<link rel="preconnect">` names, or null for a same-origin artifact base. */
  preconnect: string | null;
  /**
   * The newest committed data-store release's catalog (data platform step 1.13), or null when
   * there is none. `/app/` gives it to the browser query panel; `/app/compare/` renders no panel
   * and passes null. Resolved here because a page reads no environment variable of its own
   * (review of #432).
   */
  dataStoreCatalog: DataStoreCatalogRef | null;
}

/** The bases, inline catalog and checks for one Atlas page. A violation fails the build. */
export function atlasPageData(): AtlasPageData {
  const siteDataBase = sitePath('/data/atlas/');
  const artifactDataBase = artifactDataBaseFrom(
    import.meta.env.PUBLIC_ATLAS_DATA_BASE_URL,
    siteDataBase,
  );
  assertDataBase(siteDataBase);
  // fast-load design §B.6.1: the same strict schema the client uses.
  const { json: catalogJson } = loadPageCatalog(process.env.ATLAS_CATALOG_PATH);
  assertRequestStallOverride(
    process.env.ATLAS_CATALOG_PATH,
    import.meta.env.PUBLIC_ATLAS_REQUEST_STALL_MS,
  );
  assertE2eHooks(
    process.env.ATLAS_CATALOG_PATH,
    import.meta.env.PUBLIC_ATLAS_E2E_HOOKS,
  );
  return {
    siteDataBase,
    artifactDataBase,
    dataBasesJson: escapeInlineJson(
      JSON.stringify({ artifact: artifactDataBase, site: siteDataBase }),
    ),
    catalogJson,
    preconnect: dataOrigin(artifactDataBase),
    // A malformed or stray file in the releases directory fails the build; no release yet is null.
    // The e2e build reads the fixture release from the loopback store, every other build the
    // committed data store.
    dataStoreCatalog: latestDataStoreCatalog(
      process.env.DATA_STORE_RELEASES_DIR || '../data/releases',
      dataStoreBaseFrom(
        import.meta.env.PUBLIC_DATA_STORE_BASE_URL,
        process.env.ATLAS_CATALOG_PATH,
      ),
    ),
  };
}
