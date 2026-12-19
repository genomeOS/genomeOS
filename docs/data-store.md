# Data store

What this project holds, where, and which parts are durable. Written because three separate pod
runs had their output destroyed, and because most of what the pipeline produces is deliberately
not in git.

**Everything published lives in the public GCS data store** (data store design 2026-10-17, #468).
Anyone can download and verify it without credentials:

```bash
python scripts/fetch_data.py              # newest release into data/, every file sha256-checked
```

The store's committed public URL is `https://storage.googleapis.com/genomeos-atlas-data/` (owner decision; `docs/repo-gcloud-auth.md`).

Git keeps one manifest per release, `data/releases/<release>.json`, listing every object's path,
bytes, sha256 and source terms. Clone with `git clone --filter=blob:none` to skip the data blobs
that older commits still carry (history was not rewritten).

A source's `terms.status` is one of the five findings in `docs/non-commercial-data.md`; manifests written before step 1.3 may carry `restriction_found`, which reads as `restricted`.

## Layout

```
data/
  releases/<release>.json               committed: the data-store manifest for each release
  releases/WITHDRAWN.json               committed: keys withdrawn from serving, for the owner to delete (starts empty)
  raw/                                  fetched sources — gitignored, re-fetchable by script
    map_hbs_surveys.csv                 scripts/fetch_map_hbs.py --layer hbs
    map_g6pd_surveys.csv                scripts/fetch_map_hbs.py --layer g6pd
    afnd_populations.tsv                scripts/fetch_afnd.py
    afnd_cache/                         one HTML page per AFND population, so a re-run is free
    <source>/<harvest_version>/         reviewed raw harvests, each file pinned by sha256 (raw_harvests.RAW_HARVESTS); in the data store
  curated/                              immutable, versioned operator-reviewed inputs
    map_hbs_surveys.csv                 HbS rows plus explicit bounding-disc support evidence
  store/
    fits/       <variant>.fit.pkl       trained models — a CACHE, not an artifact (see below)
    artifacts/  <variant>__<model>__<data>/      in the data store; fetched, not tracked
                  cells.parquet         the citable per-cell surface (§5, §6)
                  observations.parquet  the exact observation table its fit consumed (#45)
                  manifest.json         what was published, and under what assumptions; written last
    models/<artifact-id>/               the artifact's trained model, a safe export (scripts/export_models.py): JSON and
                                        float64 .npy, bound to the artifact's fit input by sha256, never a pickle; in the data store
    external/<source>/                  the gnomAD, dbSNP and AlphaGenome caches the Atlas serves, pinned to their served content (raw_harvests.EXTERNAL_CACHES), no non-commercial field; in the data store
    INVENTORY.json                      checksums of what was on the publishing machine
  tables/v1/                            derived query tables (scripts/build_tables.py); in the data store
  catalog/catalog.sql                   committed: each release's catalog views (see "Query a release")
  catalog/{atlas.duckdb,tables.json}    built from catalog.sql; in the data store
  validation/                           held-out validation evidence; in the data store
reference/                              committed: Natural Earth countries (1:110m, and the 1:50m
                                        admin-0 source of the Atlas borders), Piel 2013 estimates
tests/fixtures/                         committed: tiny, hand-checkable inputs
docs/figures/                           committed: review figures
```

## What is durable and what is not

| | in git | in the data store | notes |
|---|---|---|---|
| `reference/`, `tests/fixtures/`, `docs/figures/` | **yes** | no | small, reviewable, diffable |
| `data/releases/*.json` | **yes** | **yes** (`manifests/`) | the record of what each release published |
| `data/registry/`, `data/sources/`, `data/raw/afnd_populations.tsv`, `data/store/{catalog-metadata,INVENTORY}.json` | **yes** | **yes** | hand-curated inputs, reviewed by diff |
| `data/store/artifacts/` | no (since 2026-10-17) | **yes** | the citable output; immutable once released |
| `data/store/artifacts/*/observations.parquet` | no | **yes** | each artifact's fit input, hash-pinned in its manifest; required for every new artifact. The 61 released 2026-10-17 have none and are listed (below) |
| `data/validation/` | no (since 2026-10-17) | **yes** | held-out validation evidence |
| `data/tables/v1/` | no | **yes** | derived from released bytes, never cited; each file records its inputs and sources |
| `data/catalog/catalog.sql` | **yes** | **yes** | the release's views; `atlas.duckdb` and `tables.json` beside it are in the data store only |
| `data/raw/<source>/<harvest_version>/` | no | **yes**, from the first release after 2026-11-15 | the reviewed raw harvests (`raw_harvests.RAW_HARVESTS`: AFND frequencies, MAP's HbS and G6PD surveys, the WorldPop 2020 rasters), each file pinned by sha256; immutable once released |
| `data/store/external/` | no | **yes**, from the first release after 2026-11-15 | the gnomAD, dbSNP and AlphaGenome caches the Atlas serves (`raw_harvests.EXTERNAL_CACHES`), pinned to their served content |
| `data/raw/` (other files) | no | no | stays local: the AFND page caches, `gnomad_hgdp_1kg_freqs.tsv` and any fetch output no harvest lists; re-fetchable by script |
| `data/store/models/` | no | **yes** | safe exports of fits (#471): each names its artifact, is bound to that artifact's `observations.parquet` by sha256 and lists its files; immutable once released |
| `data/store/fits/*.pkl` | no | **never** | pickles: environment-coupled, and loading one executes code. Format 3 also holds the fit's input, which is how it reaches the artifact |

## A fit is not an artifact

`surfaces.fit.save_fit` pickles the PyMC graph alongside the posterior so predictions are cheap to
repeat. That is a **cache**: pickle is coupled to the installed PyMC and pytensor, and it executes
arbitrary code on load, so it can be neither archival nor shared. It is also large — the HbS fit is
**121 MB** against a **1.1 MB** artifact, a 110x difference, because the posterior carries a draw
of `f`, `p` and `freq_pred` for every observation. The fits stay local and are **never** published to
the data store (`build_data_release.py` refuses a pickle); the artifacts are, and so is each trained
model as a safe export under `store/models/` (#471), which loads without unpickling.

The artifact is `store/artifacts/.../cells.parquet` — per-cell posterior summaries in plain
columns, readable by anything that reads parquet, and what §5 means when it says the read API
"reads precomputed artifacts and aggregates them; it never computes science".

Every row carries its `support` state, `posterior_contraction` and `dist_nearest_obs_km`. That is
not padding: §4's defence against a persuasive-but-unfounded cline is that a consumer can tell
measured from inferred without going back to the model, and the distance is carried so a stricter
threshold can be applied without refitting.

`publish()` writes **artifact format 4** (Atlas data platform design 2026-10-18 §2.5, step 1.11).
Each row also carries `h3_r0`, its cell's resolution-0 ancestor, and `h3_parent_r3`, its
resolution-3 parent (a resolution-3 cell is its own), the columns `inferred.cells_by_cell` carries
(§2.4). The file is zstd, in row groups of 8,192 rows that a range read can skip. `publish()`
recomputes both parents from `h3_index` and, before it creates the directory, refuses parents that
differ, a cell off the manifest's resolution, and a resolution coarser than 3. `read()` refuses a
format-4 `cells.parquet` whose parents, compression or row groups are not these, and a format-4
manifest without the sampling budget (`draws`, `tune`, `chains`, `target_accept`; #522), since
no format-4 artifact was ever written without one. Formats 1 to 3 stay readable as they were
written, without a budget where none was recorded, and nothing is rewritten. `inferred.cells_by_cell` v1 holds formats 1
and 2 only: formats 3 and 4 store `prior_frequency_sd` per cell and wait for its contract 1.1.

## Inputs travel with outputs

A surface can only be checked against the rows it was fitted to, and an input that lives anywhere
else can be lost: the 2026-09-16 HbS parity run pinned the sha256 of its 994 input surveys, but no
copy of the rows survived, and they had to be rebuilt from a fresh MAP export a month later (#45).
So every artifact carries its own input.

- `fit_surface` keeps the schema-validated observation frame it consumed on the fit
  (`SurfaceFit.observations`), and `save_fit` writes it into the cache (fit format 3).
- `publish_artifacts.py` writes **that** frame, not a reload, as `observations.parquet` beside
  `cells.parquet` (`genomeos/surfaces/fit_input.py`). It is exactly the rows the fit consumed, in
  its row order, as integer counts and never frequencies, under the strict frozen contract of the
  artifact's `measurement`. The bytes are deterministic in the locked environment.
- **Which counts depends on the measurement** (#133). An `allele_frequency` artifact's input is
  `contract/observations.schema.json`: `ac` alleles out of `an` chromosomes. A `carrier_frequency`
  artifact (KIR gene presence) is fitted on `ac`/`an` too, because `afnd_carriers.as_binomial`
  renames carriers over individuals so the same binomial GP can fit them, but its input is
  published as what it is: `contract/carrier_observations.schema.json`, with `carriers` out of
  `n_individuals`. The rename is the only difference, so `as_binomial` applied to the published
  table gives back the fit's frame exactly. Never pool the two kinds of table as if their counts
  were the same unit: one counts chromosomes, the other people.
- The artifact's `manifest.json` records the file's `sha256`, `bytes`, `row_count` (equal to
  `n_observations`), its `measurement` (equal to the artifact's), its `columns` and the contract
  file with its `schema_sha256`, and is written last.
- `publish_artifacts.py` refuses a fit cached before format 3 (what it consumed is unknown: refit
  it), a format-3 cache written under an earlier observation contract revision (refit it, or
  re-serialize it with its table migrated, before publishing), flags that supply rows other than
  the fit's own, and a fit with an observation footprint
  (it also consumed support points, which the table does not describe). It checks every fit's
  input before writing the first directory, so an input refusal never leaves a run half published.
- `build_data_release.py` refuses an artifact without `observations.parquet`, an empty one, or one
  whose recorded hash, size, row count, columns or measurement do not match the file and the
  artifact. It also checks the file's columns and types from its footer, without loading the
  contract: its counts must be its measurement's own columns with an integer type, it may carry no
  other measurement's counts and no column named like a frequency, its `schema_sha256` must be a
  contract revision listed in `CONTRACT_REVISIONS`, and its columns must be exactly that
  revision's in `REVISION_COLUMNS`, in order (so no surface value such as `post_mean` travels in
  it). Both tables are in `genomeos/publication/artifact_inputs.py`: when a contract is revised,
  append its digest and its columns there, and never remove or change an old entry, so an input
  released under an earlier revision stays valid. It does not read the rows: a row value the
  contract refuses is refused by the contract itself, when the artifact is published and when its
  input is read. Nothing is skipped.
- In the release manifest, `observations.parquet` carries its data source's terms alone: `map` or
  `afnd`, from the `data_version` prefix, never `worldpop`. The WorldPop grid chose the cells the
  surface is predicted on and contributed none of the input's rows. The artifact's other files
  are also tagged `worldpop` when its manifest declares a WorldPop target grid.

Artifacts released before this rule cannot gain the file, because a released artifact is
immutable: the builder also refuses any new file inside a released artifact directory. They are
named one by one, each with a reason, in `RELEASED_WITHOUT_INPUT` in
`scripts/build_data_release.py`: the 61 artifacts of release 2026-10-17. Nothing is exempt by
default. A released artifact missing from that table fails the build. An entry that no earlier
release holds is refused, so the table can never admit a new artifact, and so is an entry that an
earlier release holds with its `observations.parquet`, so the table can never hide a dropped input.
Recovering one of their inputs means publishing it under a new key (a `validation/` record, or a
refit under a new `model_version`), never adding a file to a cited directory.

## Building the P4 serving catalog

P2 publishes one immutable directory per entity. The P4 API reads one version-pinned catalog and
must not infer labels, measurement meaning, eligibility, or assumptions from directory names.
Those reviewed decisions live in `data/store/catalog-metadata.json`; build a local serving catalog
with:

```bash
python scripts/build_atlas_catalog.py --source data/store/artifacts \
    --metadata data/store/catalog-metadata.json --out data/serving/atlas-v1
```

A `--source` under `data/` is resolved through the data store first: every released artifact under it
is fetched from the committed URL and sha256-verified.
`export_atlas_web.py --store data/store` does not fetch by itself; run
`python scripts/fetch_data.py --prefix store/` before it.

The command refuses to replace an existing output, validates entity IDs, row counts and H3
resolutions, adds only mechanical H3 centre coordinates, checks that the catalog pins exactly one
data/model version, and writes `manifest.json` last. Missing observations or burden artifacts stay
explicitly unavailable; the builder never manufactures them from a surface.

`contract/atlas_catalog.schema.json` is the frozen review surface for this serving boundary. Run
`python scripts/freeze_contract.py` after an intentional catalog-contract change.

## Building the static web export

The `/app/` explorer reads `catalog.json` from the site (`website/public/data/atlas/`) and every
per-artifact object from the public web data bucket. `scripts/export_atlas_web.py` writes the
canonical, citable JSON (surface, observations and manifest per artifact, plus `catalog.json`) to
an export directory. When an artifact carries `observations.parquet` (#45), the exporter reads it
back and refuses rows reloaded from the source export that differ from it on any column the
observations JSON uses, and the manifest it serves drops `observations.path`, which names a
data-store file the bucket does not hold.

Such an artifact serves its observations JSON as a projection of that input (web format 1.1,
Atlas data platform design 2026-10-18 §2.8, step 1.10): the rows are the input itself, in the fit's
order, each adding `measurement`, `population_id`, `rsid` and `source`. Pass the registry folder it
was fitted under, `--registry data/tables/v1/reference/populations/<folder>`. The export stops before
writing the artifact when there is no registry, when its `registry_version` is not the artifact's,
when no committed release holds the input under the sha256 its manifest records, when the input
counts carriers and the web artifact does not (or the reverse), or when a row's `population_id` is
not in the registry. It prints `projected observations: <n>`. Pass
`--published-catalog website/public/data/atlas/catalog.json` to every re-export: a surface or
observations JSON the deployed catalog serves is never regenerated with other bytes, and the export
stops before writing one.

The web reads artifact formats 1 to 3 (`WEB_ARTIFACT_FORMATS` in
`genomeos/publication/web_format.py`, the `artifact_format` literals of
`website/src/atlas/contracts.ts`). A new value of that closed set is a web format MAJOR
([`web-data-format.md`](web-data-format.md)), so the exporter refuses a format-4 artifact before it
writes anything.

`export_atlas_web.py` output is an intermediate; the site build fails until `encode_atlas_web.py`
has run on it and the result is published:

```bash
python scripts/encode_atlas_web.py --in <export-dir> --out data/atlas-web --with-downloads
```

The encoder takes the first artifact's H3 sequence as the shared grid and refuses any surface
whose cells differ, writes content-addressed GOSA objects under `grids/` and `surfaces/`, decodes
every object it wrote and compares it with the JSON cell by cell, and only then adds `grids`, `web`
and `observations_bytes` to `catalog.json`. It is byte-deterministic. The objects are git-ignored;
with `--with-downloads` they and the canonical JSON are published to the public bucket (the "Public
web data bucket" section below), the JSON stays the citable download, and only `catalog.json` is
committed.

The explorer's country borders are derived too. `scripts/encode_natural_earth_borders.py` reads
`reference/ne_50m_admin_0_countries.geojson`, refuses it unless its sha256 is the pinned
revision's, and writes the committed `website/public/data/atlas/ne-50m-admin-0.borders.bin`
(positions on a 0.0001° lattice, shared borders stored once; fast-load spec §B.10). A vertex that
rounding would move into another H3 cell is snapped back into its own, at every resolution of
`catalog.json`'s `grids`, so border heights over a surface are exact. The site no longer ships the
GeoJSON. Re-run the script after changing the source, the format or the catalog's grid
resolutions; `--check` fails when the committed file is stale, and the Python tests check it byte
for byte.

## Immutability is enforced, not just documented

Artifacts are keyed `(variant_id, model_version, data_version)` and `publish()` **refuses to
overwrite**. A refit publishes under a new `model_version` and coexists with what it supersedes,
so an older citation keeps resolving. A silent overwrite is exactly the failure that guarantee
exists to prevent.

## Rebuilding from nothing

```bash
python scripts/fetch_map_hbs.py --layer hbs  --out data/raw/map_hbs_surveys.csv
python scripts/fetch_map_hbs.py --layer g6pd --out data/raw/map_g6pd_surveys.csv
python scripts/fetch_afnd.py --out data/raw/afnd_populations.tsv --cache data/raw/afnd_cache

python scripts/build_surfaces.py --hbs data/curated/map_hbs_surveys.csv \
    --g6pd data/raw/map_g6pd_surveys.csv --out data/store/fits --draws 1200
python scripts/publish_artifacts.py --fits data/store/fits --out data/store/artifacts \
    --hbs data/curated/map_hbs_surveys.csv --g6pd data/raw/map_g6pd_surveys.csv
python scripts/store_inventory.py --root data --out data/store/INVENTORY.json
python scripts/fetch_data.py                              # every released file, so the new release
python scripts/build_tables.py --release <YYYY-MM-DD>         # lists them all, with its derived tables
python scripts/build_data_release.py --release <YYYY-MM-DD>   # and its catalog; then "Public data store"
```

`publish_artifacts.py` refuses an artifact directory that any committed release already holds, even
with `--overwrite`: a released artifact is cited, so a refit publishes under a new `model_version`.
Pass it the same `--hbs`/`--g6pd`/`--afnd` inputs the fits were made from: it publishes each fit's own
record of its input and refuses rows that differ from it.

The HbS fetch command retains the untouched vendor export as raw evidence. That area-only export
intentionally fails the HbS adapter: an area class cannot establish a bounding radius from the
reported coordinate. A separately retained, immutable and versioned curated CSV must supply the
four fields defined in [the MAP spatial-support contract](map-spatial-support.md). There is no
automatic raw-to-curated conversion, and this repository does not currently contain or claim a
qualified real curated MAP source. For a runnable synthetic demonstration, use
`tests/fixtures/map_hbs_curated_synthetic.csv`. The exact 994 observations of the 2026-09-16 HbS
parity run predate that contract (their radii come from MAP's area class). They are in the data
store under `validation/hbs-piel-parity-2026-09-16/`, with their rebuild recipe in
`docs/research/hbs-piel-parity-2026-09-16.md`.

Fitting is ~20 min per variant on a laptop. **Do not run it on a pod expecting the output back**:
nothing copies `/workspace` off a pod, and that is how three runs' fits were lost. A pod can render
figures and push them to a branch (`runpod_fit.py --job surfaces` does), but a 6 MB fit has to be
produced where it will be kept.

## Public web data bucket

The website's per-artifact data is published to a public bucket that is separate from #33's
private artifact staging: it serves only encoded site data and neither pins nor replaces the citable
artifacts above. Run the steps from a checkout, with the repository-local gcloud configuration
initialised first:

```bash
python scripts/gcloud_repo.py init --account <account> --project <project>
export GENOMEOS_GCP_PROJECT=<project> ATLAS_DATA_BUCKET=<bucket>
export ATLAS_DATA_BASE_URL="https://storage.googleapis.com/$ATLAS_DATA_BUCKET/atlas/web/"
python scripts/provision_atlas_web_bucket.py --mode edge --bucket "$ATLAS_DATA_BUCKET" --dry-run
python scripts/provision_atlas_web_bucket.py --mode edge --bucket "$ATLAS_DATA_BUCKET"
python scripts/encode_atlas_web.py --in <export-dir> --out data/atlas-web --with-downloads
python scripts/publish_atlas_web.py --staging data/atlas-web --bucket "$ATLAS_DATA_BUCKET" --dry-run
python scripts/publish_atlas_web.py --staging data/atlas-web --bucket "$ATLAS_DATA_BUCKET"
cp data/atlas-web/catalog.json website/public/data/atlas/catalog.json
gh variable set ATLAS_DATA_BUCKET --body "$ATLAS_DATA_BUCKET"
gh variable set ATLAS_DATA_BASE_URL --body "$ATLAS_DATA_BASE_URL"
(cd website && PUBLIC_ATLAS_DATA_BASE_URL="$ATLAS_DATA_BASE_URL" npm run build)
python scripts/check_atlas_web_data.py --production --catalog website/public/data/atlas/catalog.json \
    --base "$ATLAS_DATA_BASE_URL" --bucket "$ATLAS_DATA_BUCKET" --dist website/dist
```

`encode_atlas_web.py --with-downloads` copies each canonical JSON byte-for-byte to its
content-addressed `downloads/` key and rewrites `surface_url`, `observations_url` and
`downloads.*.url`; every SHA-256 is unchanged. Publishing compresses each file itself (gzip level 9,
mtime 0), uploads with `--if-generation-match=0`, and treats the decoded SHA-256 and size in object
metadata as identity: an identical object is skipped and a different one is a hard error, never an
overwrite, so a second run skips everything. The catalog commit comes last, after the deploy gate
passes against the bucket.

If provisioning stops right after creating the bucket (the ownership label is a separate update),
confirm that `gs://<bucket>` is the bucket just created (same project, no objects), run
`python scripts/gcloud_repo.py run storage buckets update gs://<bucket> --update-labels=genomeos-purpose=atlas-web`,
then re-run provisioning. If publishing reports a failed post-upload verification, resolve that
object with the owner before any re-run, because a re-run does not repair it: it skips the object
as identical when the object's identity metadata matches the catalog, and stops with a hard error
when it does not.

### Re-encoding after the per-artifact files left the repository

`main` tracks only `catalog.json`. To re-encode (after a codec change, say), first rebuild an export
tree, either with a full `scripts/export_atlas_web.py` run from the store, or by downloading the
published tree and adding the repository catalog (its keys already name the downloaded files):

```bash
python scripts/gcloud_repo.py run storage cp -r "gs://$ATLAS_DATA_BUCKET/atlas/web/*" <export-dir>/
cp website/public/data/atlas/catalog.json <export-dir>/catalog.json
(cd website && ATLAS_DATA_DIR=<export-dir> npx vitest run tests/atlas-public-data.test.ts)
```

The integrity test runs from `website/`, so `<export-dir>` must be an absolute path there. It
proves the download decompressed to the catalog's bytes. Then run
`encode_atlas_web.py --in <export-dir> --out <staging> --with-downloads`, publish, and copy only
`<staging>/catalog.json` back into the repository. The surface and observations JSON must stay
byte-identical: their SHA-256 values are in the catalog and in every citation, and a changed digest
is a new publication, not a re-encode. `scripts/build_atlas_e2e_fixture.py --from-dir <export-dir>`
regenerates the browser-test fixture from the same tree.

## Public data store

Every file a release lists is served from a dedicated public bucket, separate from the web-data bucket
above (data store design 2026-10-17 §3): `https://storage.googleapis.com/genomeos-atlas-data/`. Each object is raw bytes at
`releases/<release>/<path>`, with the manifest copy at `manifests/<release>.json`,
`Cache-Control: public, max-age=3600`, so a takedown reaches readers within an hour (#473), and the sha256 in object
metadata. Keys never change meaning: a later release reuses an earlier key for a byte-identical file,
and the builder refuses a released artifact whose bytes changed.

- Anyone may read an object by key (`roles/storage.legacyObjectReader`), but nobody may list the
  bucket. The keys come from the manifest.
- Object versioning and a 30-day soft delete back up the no-overwrite uploads. They are not a
  substitute for them.
- The bucket's URL and name are committed in `genomeos/publication/data_release.py`, and any other
  value is refused. The project id is never committed (`docs/repo-gcloud-auth.md`).
- CORS (`deploy/data-store-cors.json`) lets any origin `GET` and `HEAD` and lets a page read
  `Content-Range` and `Accept-Ranges`, so DuckDB-WASM can range-read a release's Parquet files and
  `catalog/atlas.duckdb` in a browser (Atlas data platform design 2026-10-18, step 1.13). GCS also takes
  the request headers a preflight may ask for from `responseHeader`, so it lists `Range` too. Once
  provisioning has applied it, `python scripts/check_data_store_cors.py` probes the newest release
  anonymously from `https://genome-os.org`: a preflight, a ranged GET that must return 206 with the
  manifest's byte count in `Content-Range`, and a HEAD that must return `Accept-Ranges: bytes`. Each
  request carries its own `?probe=<random hex>` query, so the probe sees the bucket's live CORS at once.
  Browsers send no such query. Google's edge cache keeps an object for its `max-age=3600` with the CORS headers it
  was stored under, ignores a request's `Cache-Control: no-cache`, and cannot be invalidated. For up to
  an hour after a CORS change, a page (DuckDB-WASM, or the live browser check) can still get the old
  headers for any object fetched in full in the hour before the change, for example by
  `fetch_data.py --verify-remote`. Wait an hour after the CORS change, which is also an hour after any
  such download, before running a live browser check.

**Reading** needs no credentials. [`data-access.md`](data-access.md) is the reader's guide: lookups
first, then downloads, offline mode and citing. Run `scripts/fetch_data.py`. Downloads stream into
`data/.fetch-partial/`, are checked against the manifest's byte count and sha256, and only then are
renamed into place; a local file that differs is a hard error and is never overwritten. Without the
repository, `manifests/<release>.json` in the bucket is the same manifest.

```bash
python scripts/fetch_data.py --list                      # what the newest release holds
python scripts/fetch_data.py --prefix validation/        # one subtree
python scripts/fetch_data.py --verify-local              # hash local files against the manifest
python scripts/fetch_data.py --verify-remote             # hash new keys in full, HEAD reused ones; writes nothing
```

**Publishing a release.** A maintainer uploads as the service account `data-store-publisher`,
impersonated from their repository-local login. Provisioning never creates a key for it. On this
bucket it holds `roles/storage.objectCreator` plus the custom role `dataStoreReader` (exactly
`storage.objects.get` and `storage.objects.list`). So it can add new objects, read objects and list
their names, but it cannot overwrite or delete an object or change a setting. The list permission is
needed because `gcloud storage cp` lists the destination key as a prefix before every upload of a new
key, and that listing fails without it. The get permission covers `publish_data_store.py`'s metadata
reads and post-upload checks, so publishing does not depend on the public read grant. Project
editors and owners can still do more than this ([`cost-controls.md`](cost-controls.md), "Project-wide
access"). This is the current mechanism and the
base for the planned automation, in which CI refits when a dataset changes and uploads through
GitHub→GCP Workload Identity Federation (data store design §7). That automation is not built yet.

Once, as the owner (admin rights; `<maintainer>` is the account that will publish):

```bash
export GENOMEOS_GCP_PROJECT=<project>
python scripts/provision_data_store_bucket.py --dry-run            # idempotent; changes only what differs
python scripts/provision_data_store_bucket.py
python scripts/provision_data_store_publisher.py --account <maintainer> --dry-run
python scripts/provision_data_store_publisher.py --account <maintainer>
```

For every release, as the maintainer:

```bash
python scripts/gcloud_repo.py auth login
python scripts/gcloud_repo.py init --account <maintainer> --project <project>
export GENOMEOS_GCP_PROJECT=<project>
python scripts/fetch_data.py                                       # the previous release, locally
export ATLAS_DATA_BASE_URL="$(gh variable get ATLAS_DATA_BASE_URL)" WEB_OBSERVATIONS="$(mktemp -d)"
jq -r '.artifacts[].observations_url // empty' website/public/data/atlas/catalog.json |
    while read -r url; do                                          # the served observations JSON, anonymously
        curl -fsS --compressed --create-dirs -o "$WEB_OBSERVATIONS/$url" "$ATLAS_DATA_BASE_URL$url"
    done
python scripts/build_tables.py --release <YYYY-MM-DD> \
    --web-observations "$WEB_OBSERVATIONS"                         # the derived tables/ files
python scripts/export_models.py --fits data/store/fits --artifacts data/store/artifacts --artifact <id>
                                                                   # each new artifact with a fit input; repeat --artifact
python scripts/build_data_release.py --release <YYYY-MM-DD>        # commit data/releases/<release>.json
                                                                   #   and data/catalog/catalog.sql
python scripts/smoke_catalog.py --catalog data/catalog/atlas.duckdb --local data/   # parity smoke: golden
git tag -a data-release-<YYYY-MM-DD> -m "data release <YYYY-MM-DD>"  # on the release commit
git push origin data-release-<YYYY-MM-DD>                          # before anything is uploaded
git ls-remote --exit-code origin refs/tags/data-release-<YYYY-MM-DD>
git push origin <branch>                                           # the release branch; open its PR as a draft
gh pr create --draft --base main                                   # its body lists what the owner must confirm
gh pr checks <n> --watch                                           # CI passes; the owner confirms in the PR
export CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT=data-store-publisher@$GENOMEOS_GCP_PROJECT.iam.gserviceaccount.com
python scripts/publish_data_store.py --dry-run
python scripts/publish_data_store.py                               # gcloud warns it is impersonating; expected
unset CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT
python scripts/fetch_data.py --verify-remote                       # anonymous: new keys in full, reused by HEAD
python scripts/smoke_catalog.py --release <YYYY-MM-DD>             # anonymous: parity smoke: golden
```

`build_tables.py` writes the release's `tables/v1/` files from the released bytes (Atlas data platform
design 2026-10-18 §2.4). Its `fit_inputs` stage (§2.8, step 1.9) also reads the observations JSON the
website serves, one per served artifact, which the loop above downloads with no credentials from the web
bucket's base (the repository variable `ATLAS_DATA_BASE_URL`; `--compressed` because the objects are stored
gzip-encoded). Each file must have the `observations_sha256` that `catalog.json` records, so a stale or
partial download stops the build. A served JSON that differs from the published AFND ingest in any
record or field also stops it. Never loosen the comparison: list the artifact in `WEB_JSON_REFUSED`
(`scripts/build_tables.py`) with its reason, in a reviewed commit of its own, and its `fit_input_evidence`
becomes `none` with that reason. `build_data_release.py` then builds the catalog in two passes: it keys every
file outside `catalog/` and checks every `tables/` file again (§2.7 checks 1, 2, 6, 9 and 10), writes
`catalog/catalog.sql` over those keys, builds `catalog/atlas.duckdb` from it twice over the local copies
and requires identical bytes, writes `catalog/tables.json`, checks both against the keys and
`data/releases/WITHDRAWN.json` (check 7), and only then writes the manifest. It prints
`catalog: <n> views over <m> files; atlas.duckdb <bytes> bytes, identical over two builds`. A file the
catalog lists but the tree lacks stops the build with the `fetch_data.py --prefix` that fetches it, and
nothing else may sit under `data/catalog/`. The smoke counts `evidence.parity_observations` and the
sampling discs within 500 km of Lagos against the golden counts (check 8).

`export_models.py` writes each artifact's model to `data/store/models/<artifact-id>/` from its saved
fit, and refuses an artifact that does not publish its fit input or whose model a release already
holds. The release refuses a pickle or an object-dtype `.npy` anywhere (R0), a model whose artifact
publishes no fit input in this release or an earlier one, a model exported from another input, and a
model directory whose files are not exactly the ones its `manifest.json` lists with their sha256s. A
released model directory is closed like an artifact: it cannot gain a file. The build prints
`store/models: <n> model(s), each bound to its artifact's fit input`, or `store/models: absent (…)`
with the reason, such as `no released artifact has a fit input`.

**The release guard** (Atlas data platform design 2026-10-18 §4.2). A release's free whole-file
bytes that no zero-egress host holds total at most 2 GiB (`access_policy.OPEN_RELEASE_GCS_MAX_BYTES`),
so serving it once costs us at most $0.24. Phase 1 has no mirror and no lookup set, so that is every
byte the release lists: the build prints `release guard: <bytes> bytes are within the 2 GiB cap`, and
over the cap it fails before the manifest is written. The fixes are a zero-egress mirror, declaring a
lookup set, an override, or an owner PR that raises the cap with the new worst case.

Upload only after the release PR is open as a draft, CI passes on it, and the owner has confirmed
every item its body asks about, such as the release's `cite_as` or a measurement the release takes
from a reviewed table. An uploaded release is immutable, so a correction after the upload needs a
new release.

Merge the release manifest only after publishing and the anonymous `--verify-remote` and smoke pass:
`fetch_data.py` reads the newest committed manifest, so a merged manifest whose objects are not yet
uploaded breaks every fetch on `main`.

Tag the release commit and push the tag before uploading. Every `tables/` file records the commit
that built it (`genomeos.git_sha`; `build_tables.py` stamps `HEAD`), and check 9 resolves the file's
`git:` inputs at that commit (Atlas data platform design 2026-10-18 §2.7). The upload is immutable,
but a branch commit is not durable. A squash or rebase merge leaves it off `main`, and the head branch
is deleted on merge, so afterwards only GitHub's pull-request ref would hold it. The release commit
descends from the stamped one, so its tag keeps the stamped commit on GitHub whatever happens to the
branch. Check that with `git merge-base --is-ancestor <sha> data-release-<YYYY-MM-DD>`, where `<sha>`
is the commit the files record:

```sql
SELECT DISTINCT decode(value) FROM parquet_kv_metadata('data/tables/v1/**/*.parquet')
WHERE decode(key) = 'genomeos.git_sha';
```

Merge the release PR with a merge commit, not squash or rebase, so the stamped commit is on `main`
too. Never rebase a branch past a stamped commit; merge `main` into it instead.

Publishing checks every local file against the manifest, describes every key before uploading
anything, uploads absent objects with `--if-generation-match=0`, skips identical ones, treats any
other existing object as a hard error, verifies size, md5 and metadata after each upload, and uploads
the manifest copy last. Nothing is ever deleted or overwritten. The identity enforces this as well:
even without the precondition, replacing an object needs `storage.objects.delete`, which the
publisher does not have.

If the budget kill switch has made the bucket private ([`cost-controls.md`](cost-controls.md)),
publishing still works, because the publisher reads through its own role. The anonymous
`fetch_data.py --verify-remote` check fails until the owner re-enables public access.

**What is not published.** Fits are pickles and are never published; their safe exports are
(`store/models/`). From the first release after 2026-11-15 (step 1.8), every release publishes the
reviewed raw harvests under `raw/<source>/<harvest_version>/` (`raw_harvests.RAW_HARVESTS`: the AFND
frequency harvest, MAP's HbS and G6PD survey exports and the WorldPop 2020 rasters, every file pinned
by sha256) and the gnomAD, dbSNP and AlphaGenome caches the Atlas serves under `store/external/`
(`raw_harvests.EXTERNAL_CACHES`); the build fails if any of them is missing locally. Every other file
under `data/raw/` stays local and in the interim Hugging Face mirror (`scripts/sync_store.py`): the
AFND page caches and `gnomad_hgdp_1kg_freqs.tsv` wait on the owner's step 1.8 scope decision, and a file
in a harvest's folder that the harvest does not list fails the build. The whole-genome recount cites
gnomAD's VCFs instead of re-hosting them (D17), and per-sample gnomAD metadata is never hosted.

## Query a release

Each release publishes a catalog (Atlas data platform design 2026-10-18 §2.6): `catalog/atlas.duckdb`,
a views-only DuckDB file that any DuckDB from 1.2 attaches read-only over HTTPS, with no account, and
`catalog/tables.json`, which lists every file the views read (key, URL, sha256, bytes, rows, access)
for Polars, pandas, R or `curl`. Its key is under the release that built it:

```sql
ATTACH 'https://storage.googleapis.com/genomeos-atlas-data/releases/<release>/catalog/atlas.duckdb'
    AS atlas (READ_ONLY);
SELECT * FROM atlas.meta.release;                     -- release, manifest key, how to cite it
SELECT count(*), sum(an), sum(ac) FROM atlas.evidence.parity_observations;
SELECT * FROM atlas.inferred.artifacts WHERE variant_id = 'chr11-5227002-T-A';
```

Each view names its files by key, so nothing lists the bucket, and a filter on a partition column
such as `h3_r0` skips the files and row groups it rules out. Every view leaves out the files
`meta.withdrawn` lists, and the `inferred` views every row of an artifact whose `cells.parquet` is
withdrawn; the owner then deletes the withdrawn bytes, so an older catalog that names them fails
loudly rather than serving them (§2.9). Remote reads are not hash-checked. To read verified local
copies instead, fetch what you need and point the catalog at them before querying (keep `=` out of
that folder's path, which DuckDB would read as a partition):

```bash
python scripts/fetch_data.py --prefix catalog/ --prefix tables/ --prefix validation/
```

```sql
SET VARIABLE genomeos_local = 'data/';                -- 'data' works too; unset it to read over HTTPS
ATTACH 'data/catalog/atlas.duckdb' AS atlas (READ_ONLY);
```

`meta.release` names the manifest's key, not its sha256, because the manifest lists the catalog.
Measured observations and inferred surfaces stay in separate schemas and are never joined by a view.
