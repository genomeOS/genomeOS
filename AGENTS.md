# genomeOS — conventions for agentic contributors

Most contributions to this repository are made by coding agents. This file is the contract.
Read it fully before writing code; it is short on purpose.

[`CONTRIBUTING.md`](CONTRIBUTING.md) is the shorter route in — which doc to read for which
workstream, and the gate list — and points back here. It routes; this file rules.

## Read first

1. [`docs/overview.md`](docs/overview.md) — what the project is and why. Non-negotiable context.
2. [`docs/scientific-engineering-objectives.md`](docs/scientific-engineering-objectives.md) —
   the scientific claims, engineering deliverables, interfaces, and acceptance evidence for P0–P5.
3. [`docs/superpowers/specs/2026-08-22-genome-os-atlas-v1-design.md`](docs/superpowers/specs/2026-08-22-genome-os-atlas-v1-design.md)
   — the Atlas design. **Cite the section you are implementing in your module docstring**, e.g.
   `design §7.1`.
4. The plan for your sub-project, e.g.
   [`docs/superpowers/plans/2026-08-22-atlas-data-foundation.md`](docs/superpowers/plans/2026-08-22-atlas-data-foundation.md)
   (P0 + P1). Plans are task-by-task with tests specified; follow them rather than improvising.
5. [Issue #3](https://github.com/genomeOS/genomeOS/issues/3) if you are touching data ingestion —
   it explains what every source is for and what its access terms are.
6. [`docs/literature-evidence-curation.md`](docs/literature-evidence-curation.md) and its linked
   schema-tested examples if you are extracting or importing publication evidence.
7. [`docs/panukb-architecture.md`](docs/panukb-architecture.md) if you are touching the
   Pan-UKB evidence slice.
8. [`docs/web-data-format.md`](docs/web-data-format.md) if you are changing anything the website's
   Atlas reads from Python (`catalog.json`, the GOSA objects, the exported JSON). That shared format
   is versioned; the page says what is a MAJOR or a MINOR change and how to bump it.

## Scientific contract before implementation

Every task must state four things before methods are chosen:

1. the scientific objective or product claim;
2. the measurable output and acceptance evidence;
3. the engineering component and public interface that produce it;
4. the assumptions, refusal conditions, and downstream consumers.

Prefer the smallest implementation or experiment that can reject or support the claim. A model
metric without a scientific interpretation target is not an objective. Never silently substitute
a dataset, method, coordinate, default, or success criterion when the specified one is unavailable.

## Check the issues before you start — open *and* closed

The [issue tracker](https://github.com/genomeOS/genomeOS/issues) is the project's record of what
has been done, what was decided and why, and what still needs doing. Search it before writing
anything.

```bash
gh issue list --state all --search "registry adapter"   # or the GitHub UI
```

- **Open issues are the work queue**, grouped into four milestones and labelled with a
  sub-project, a skill, and a priority. Everything planned for v1 is already logged; much of the
  P2 modelling research opened since sits outside the milestones, so filter by label as well as
  by milestone.
- **Closed issues carry the decisions.** Closed as *completed* means the work exists — read it
  rather than redoing it, and note that its approach is probably the house pattern. Closed as
  *not planned* means it was considered and rejected; reopening that needs an argument in the
  issue, not a fresh PR.
- If what you are about to do has no issue, that is a signal. Either you have found a genuine
  gap — file it — or the work is out of scope.

## Filing work

- **Found a bug?** Open an issue. Include what you ran, what happened, and what you expected. If
  it breaks an invariant below, say which one.
- **Want a new feature?** **Open an issue first and let it be triaged** — do not arrive with an
  unrequested feature PR. Priority here is derived from the dependency graph, so unscheduled
  features displace critical-path work even when they are good ideas. Check the deferred list in
  [`docs/overview.md`](docs/overview.md) first: P6–P12 are deliberately out of scope for v1, and
  their absence is a decision rather than an oversight.
- **Improving the design, the dataset scores in
  [#3](https://github.com/genomeOS/genomeOS/issues/3), or the statistics?** Very welcome — comment
  on the relevant issue or open a new one.
- New issues are auto-added to the board as `Backlog`. Apply the four label families if you can;
  if you cannot, say so in the issue body so it can be triaged.

## Invariants

Violating one of these is a bug, not a style choice. They exist because the failure modes they
prevent are documented and expensive (design §4).

- **Observations and surfaces are never conflated.** Observations are measured; surfaces are
  inferred. Separate tables, separate layers, separate provenance. No code path may produce a
  view where a user cannot tell which is which. (§4, §5)
- **No inference on the serving path.** All fitting is offline and batch. The read API reads
  precomputed artifacts and aggregates them; it never computes science. (§5)
- **Schema violations are hard errors.** Never silently drop a row, coerce a bad value, or
  substitute a default. A population label with no coordinate must fail the build loudly. (§12)
- **`uncertainty_radius_km` has no default. The ascertainment fields
  (`sampling_design`, `disease_ascertainment_excluded`, `cohort_id`) have no defaults.** A source
  adapter that cannot supply them is incomplete, not ready to merge. (§6, §7.1)
- **Artifacts are immutable**, keyed by `(variant_id, model_version, data_version)`. A model
  change publishes new artifacts; it never mutates a map someone has cited. (§5)
- **Masked cells (`unknown`, `prior_dominated`) are excluded from every aggregation statistic**,
  and the excluded fraction is returned with the result. (§7, §10)
- **The variant-class policy is enforced server-side.** Behavioural, cognitive and anthropometric
  traits are ineligible for burden rendering, for every caller. Never move this check into a
  prompt, a client, or a config flag. (§13)
- **Science modules carry no HTTP or I/O dependency**, so they unit-test directly against
  published numbers. Thin wrappers do the serving.
- **Determinism.** `SEED = 42` in any module with a stochastic path. Offline functions must be
  deterministic given `(config, data_version, seed)`.

### Publication-evidence safeguards

- Never turn uncertainty or missingness into plausible metadata. Do not invent or default a
  coordinate, radius, population identity, sample/cohort ID, assay, sampling design, disease
  ascertainment, date, denominator, count, allele orientation, citation, source locator, reviewer,
  or reuse check.
- An unverified or uninspected value may not be represented as `reported` or `derived`. Automated
  and LLM output is always `automated_proposal`/`pending`; the extractor cannot be its verifier.
  Use the exact `not_reviewed`, `not_reported`, or `ambiguous` field state instead.
- Every literature row has exactly 19 field-evidence decisions. Notes never substitute for a
  structured field or evidence locator. Only the closed, executable derivation allowlist may create
  a value not printed literally by the source.
- The absence of a named licence is not itself a restriction, but it is not proof that a check was
  performed. Inspect and log every contributing source. A completed check with no explicit
  restriction is `no_restriction_found`; an unperformed check is `not_checked`; any explicit
  restriction wins.
- Refusal is a valid output. Never add a `force`, fallback, eligibility, or permissive option to
  make an incomplete literature row enter P1. Geography comes only from an exact P0 alias and its
  reviewed `uncertainty_radius_km`.

## Module and configuration boundaries

- Each module has one scientific or engineering responsibility and an explicit typed interface.
  Dependencies point inward toward schemas and domain functions; orchestration, storage, HTTP,
  and UI remain adapters around them.
- Connect modules through versioned schemas or artifact contracts, not imports of private
  implementation details. Keep observations, surfaces, burden, serving, and rendering independently
  replaceable.
- Configuration enters at composition boundaries through typed settings or explicit function
  arguments. Do not read environment variables, global state, networks, or files from pure science
  modules. Do not add a config switch for a scientific or governance invariant.
- Avoid optional abstractions, registries, factories, and fallback paths until two real consumers
  require them. Modularity means narrow contracts, not more layers.
- Keep files agent-readable. Target at most 500 logical lines per production module. At 800 lines
  or 50 KiB, split by responsibility before adding features unless a documented reason makes the
  split less coherent. Generated files and frozen contracts are exempt. Run
  `python scripts/check_module_size.py`.
- A module must be understandable from its docstring, public types/functions, and directly relevant
  tests without loading the whole repository. If not, narrow the module or add a short focused design
  note; do not compensate with a larger prompt.

## Deliberate behaviours — do not "fix" these

These look like missing error handling or missing defaults. They are the design. Changing any of
them requires an issue and a decision, not a commit.

| Looks like | Actually is |
|---|---|
| `genomeos/ingest.py` refuses generic `pval_*` columns unless given an explicit encoding | **Fail-closed by design.** Pan-UKB's own documentation contradicts itself about whether files carry `ln(p)` or `-log10(p)`. A "sensible default" here silently mis-scales every p-value. |
| Required fields with no fallback value | See the invariants. A missing coordinate or ascertainment design must break the build. |
| The pipeline emitting *no* number for a cell | A **refusal**, and a valid output. Emitted when support is `unknown`, no penetrance estimate exists, or no population denominator exists. (§9) |
| Bounded list endpoints, no bulk export, no arbitrary SQL | Deliberate. Full-matrix exports are not REST operations; ~7,228 phenotypes × 29M variants must never be flattened into rows. |
| Region queries disabled by default (`PANUKB_REGION_QUERY_ENABLED`) | Feature-flagged on purpose, with a row cap. |

## Repository layout

One installable package, `genomeos/`, holding both workstreams:

```
genomeos/
  api.py cli.py db.py ingest.py models.py schemas.py tabix.py   # Pan-UKB evidence API
  registry/      schema.py build.py sources/                    # P0 — population registry
  observations/  schema.py ingest.py sources/                   # P1 — observations store
  observations/sources/gnomad_recount/                          # D18 whole-genome recount (data platform §2.10)
  surfaces/      fit.py mask.py                                 # P2 — surface inference
  burden/        expressions.py propagate.py                    # P3 — burden engine
  validation/    hbs_parity.py                                  # golden tests (§8)
  reference/     piel2013.py                                    # published parity targets
  geo/           h3util.py population.py                        # H3 indexing, denominators
contract/        *.schema.json      # frozen pandera schemas; CI fails on drift
scripts/         build_registry.py build_observations.py freeze_contract.py
```

**Note for anyone reading the plans:** Plan 1 specifies `src/genomeos/` with `uv` and hatchling,
because it was written when the repo was empty. The Pan-UKB service landed first, and moving it
to a `src/` layout would have broken a deployed container for no design benefit — the import
paths are identical either way. The Atlas modules are therefore subpackages of the flat
`genomeos/` package. **Do not migrate the layout** as a side effect of another task.

The heavy Atlas dependencies (pandera, pandas, pyarrow, duckdb, h3) live in the `atlas` extra,
PyMC/PyTensor in a `surfaces` extra, and rasterio in a `geo` extra, so the API container carries
none of them. Install everything with `.[dev,atlas,surfaces,geo,figures]`.

**Inference engine:** PyMC (NumPyro NUTS), *not* R-INLA-SPDE, despite what design §7 names. The
reasoning and the rejected alternatives are in #34; do not reintroduce an R toolchain without
reopening that decision. Published surfaces and the HbS parity run use an inducing-point GP on H3
cells (#105; `scripts/build_surfaces.py` sets `approximation="inducing"`). HSGP, the approximation
#34 chose, remains available in `genomeos/surfaces/config.py`. The likelihood is beta-binomial by
default (#83). Amending §7 itself, including the Matérn-3/2 versus 5/2 kernel question, is #85
and wants expert review.

## Commands

Current, and what CI must keep passing:

```bash
python -m pip install -e '.[dev,atlas,surfaces,geo,figures]'   # add [postgres] or [tabix] as needed
# plus bcftools >= 1.21, bgzip and tabix on PATH for the D18 recount (CI installs bioconda's 1.23.1)
ruff check .                              # lint; CI runs this
python scripts/freeze_contract.py --check # contract drift; CI runs this
python scripts/check_module_size.py        # agent-readable module budget; CI runs this
python scripts/check_private_files.py      # tracked-file privacy gate; CI runs this
python scripts/check_commercial_use.py     # non-commercial data marking; CI runs this
python scripts/smoke.py                    # mandatory fast verification; CI runs this
pytest                                    # CI runs this
pytest -m network                         # tests that stream public gnomAD bytes anonymously; deselected by default

cd website && npm ci                      # website gates run from website/ on Node 24
npm run format:check                      # prettier; CI runs this
npm run check                             # astro check / TypeScript; CI runs this
npm test                                  # vitest unit and content contracts; CI runs this
npm run build && npm run check:links -- dist /    # site build and links; CI runs this
npm run build:fallback && npm run check:links -- dist-fallback /genomeOS/  # CI runs this
npm run test:e2e                          # Playwright browser + accessibility; CI runs this
npm run build:deployed && npm run test:performance:marketing  # performance budgets; CI runs this
cd ..

genomeos init-db                          # Pan-UKB API
uvicorn genomeos.api:app --reload
python scripts/http_smoke.py --base-url http://127.0.0.1:8000  # live API + preview proof
```

The default `pytest` needs the network once per machine: `tests/test_lookup_gate.py`, the data
platform's step 2.7 gate, runs `INSTALL httpfs`, which downloads DuckDB's httpfs extension from
extensions.duckdb.org when `~/.duckdb/extensions/` lacks it. The gate is not marked `network`, so the
default `-m 'not network'` still runs it, and CI runs it unskipped. Offline, without the extension, it
fails with an HTTP or extension error; run it once online first.

The website gates are the `pages` workflow's `validate`, `e2e` (four shards) and `performance
budgets` jobs, and CI runs them **only when a PR touches one of the paths in that workflow's
`on.pull_request.paths`**: `website/**`, `genomeos/publication/**`,
`scripts/check_atlas_web_data.py`, `requirements.lock`, the CORS config and the workflow itself.
(`validate` also checks the published Atlas data, but only on same-repository runs, since fork PRs
get no repository variables.) Run them yourself whenever you change `website/` *or what it
consumes*: `website/src/atlas/contracts.ts` is one half of a two-sided payload contract whose other
half is `scripts/export_atlas_web.py`. A PR that changes only the exporter does not trigger the
`pages` workflow, so the Python gates can pass while the TypeScript half is broken — on #295 it was
`npm run check` that caught fixtures missing a newly required field (#296).

The fixture-backed diagnostic preview is at `/preview`. It proves the P4 read path only and is
not the P5 product UI. Demo artifacts are synthetic, mounted read-only in containers, and must
never be presented as scientific results.

Rebuild the Atlas stores from fixtures (the end-to-end check):

```bash
rm -rf data/registry-fixture-v1 data/observations   # releases are immutable; see below
python scripts/build_registry.py --hgdp tests/fixtures/hgdp_populations.tsv \
  --literature-populations tests/fixtures/literature/promotable/populations.tsv \
  --literature-aliases tests/fixtures/literature/promotable/aliases.tsv \
  --release-version 0.1.0 --out data/registry-fixture-v1
python scripts/build_observations.py --registry data/registry-fixture-v1 \
  --gnomad tests/fixtures/gnomad_hgdp_1kg_freqs.tsv \
  --map-surveys tests/fixtures/map_hbs_curated_synthetic.csv \
  --out data/observations
```

It should report `registry 0.1.0+sha256.…: 6 populations, 6 aliases`, four counted MAP refusals,
and `observations v0.1.0: 11 rows, 2 variants`. Do not add the literature fixtures to this
command: the promotable rows resolve through a literature alias (`Sami`) that `build_registry.py`
cannot yet add, so `build_observations.py` correctly refuses them with `UnmappedPopulationError`.
`tests/test_build_scripts.py` builds a registry that carries those aliases and covers literature
promotion end to end. `build_registry.py` refuses an existing `--out` by design, because registry
releases are immutable, so the first line clears these local, gitignored outputs before a re-run.

`--gnomad` is the optional curated route, a fixture-backed per-population TSV; whole-genome rows come
only from `scripts/recount_gnomad_hgdp_1kg.py` (data platform §2.10, D18).

**If you change a schema, run `python scripts/freeze_contract.py` and commit the `contract/`
diff.** That diff is the review surface for schema change; CI fails if it is stale.

### Reproducing the environment exactly

The bounds in `pyproject.toml` are ranges, so two contributors following the install line above
can end up on different versions of the libraries that decide behaviour. That is not theoretical:
`pymc>=5.16` resolved to **6.3.1**, and PyMC changed how NUTS options are passed between 5.x and
6.x — enough for two people to disagree about what the code does while both being right about
their own environment. Upper bounds are now declared for the libraries this has bitten.

`requirements.lock` pins every package exactly, generated universal so it installs on macOS, on
Linux CI and on a pod:

```bash
uv venv --python 3.12 && source .venv/bin/activate
uv pip install -r requirements.lock
uv pip install -e . --no-deps    # a uv venv has no pip, so `python -m pip` fails here
```

Regenerate it when a dependency changes, and commit the diff. **`--upgrade` is not optional**, and
the reason is easy to miss: writing to an existing `--output-file` makes uv treat the pins already
in it as *preferences*, so it holds versions steady to minimise churn. Without `--upgrade` a
widened bound in `pyproject.toml` changes nothing and the lock silently keeps the old pin.

That is not hypothetical — it happened while writing this section. After restoring
`fastapi>=0.115,<1`, the regenerated lock still pinned `0.119.1`; resolving the same requirement to
stdout gave `0.141.1`. `--refresh` (which busts uv's persistent *index* cache) is a different knob
and did not help, because the stale value was coming from the output file, not the cache.

```bash
uv pip compile pyproject.toml --universal --upgrade --extra dev --extra atlas \
    --extra surfaces --extra geo --extra figures --python-version 3.12 \
    --output-file requirements.lock
```

**Before arguing about library behaviour, run `python scripts/env_report.py`.** It prints the
installed versions and then *empirically* shows where NUTS options land in your environment, by
spying on `sample_jax_nuts`. A disagreement about `nuts=` versus `nuts_sampler_kwargs` is almost
always a version difference, and this turns two readings of the same source into two comparable
outputs. It will also show you if your venv has drifted out of the declared bounds, which is worth
checking before trusting a local test run.

**Verifying a branch in a git worktree needs care: `.venv` is an editable install pinned to the
main checkout.** Running that interpreter from a worktree can import the *main checkout's* code
rather than the worktree's, so the gates pass or fail against a tree you are not reviewing, with no
error to say so. Either `cd` into the worktree first, so its path precedes the `.pth` entry on
`sys.path`, and then **confirm it**:

```bash
python -c "import genomeos; print(genomeos.__file__)"   # must print the worktree path
```

or build a fresh environment inside the worktree from `requirements.lock` as above. Do not assume
the first worked without printing the path — this has already invalidated one "all gates pass"
report. Note `ruff` is not on `PATH`; use `.venv/bin/ruff`.

### Data lives in the public data store, not in git

Published data (surface artifacts, validation evidence and copies of the curated inputs) lives in a
public GCS data store; [`docs/data-store.md`](docs/data-store.md) is the runbook and
[`docs/superpowers/specs/2026-10-17-data-store-on-gcs-design.md`](docs/superpowers/specs/2026-10-17-data-store-on-gcs-design.md)
the design. Git keeps one manifest per release, `data/releases/<release>.json`.

- Clone with `git clone --filter=blob:none`: older commits still carry the data blobs (history was
  not rewritten), and a blobless clone fetches them only if you check those commits out.
- `python scripts/fetch_data.py` downloads a release into the git-ignored `data/` over public HTTPS
  from the committed URL `https://storage.googleapis.com/genomeos-atlas-data/`, with no credentials, and verifies every sha256. Scripts that read
  `data/store` resolve their inputs through it. The committed URL is the truth: a
  `GENOMEOS_DATA_BASE_URL` naming anything else is refused.
- Never commit a new artifact, validation output or other generated data file under `data/`. Publish
  it in a new release (`build_data_release.py`, then `publish_data_store.py` through the gcloud
  wrapper). A released artifact is immutable; the tools refuse to change one. Today a maintainer runs
  the upload, impersonating the upload-only `data-store-publisher` account; it is the base for planned
  CI automation (refit on data change, upload through GitHub→GCP Workload Identity Federation).
- Cloud spend has a monthly budget, and at 150% of it a kill switch makes the data-store bucket
  private until the owner restores it. If `fetch_data.py` suddenly gets permission errors, check
  [`docs/cost-controls.md`](docs/cost-controls.md) before debugging anything else.
- A public, read-only bucket's URL may be committed. Project ids and numbers, accounts and credentials
  may not ([`docs/repo-gcloud-auth.md`](docs/repo-gcloud-auth.md)).
- Never publish a pickle (a fitted model's `.fit.pkl`). Loading one from the internet executes code.

`sqlite:///./genomeos.db` is the local default; production requires a PostgreSQL `DATABASE_URL`.
GCP operations must go through the [repository-local gcloud wrapper](docs/repo-gcloud-auth.md) —
never bare `gcloud`.

## Mandatory smoke and privacy gates

- Run `python scripts/smoke.py` after every code, configuration, schema, dependency, or runtime
  change. Run the focused tests for the touched behavior as well. Before a PR, also run the full CI
  commands above. Never claim completion without reporting exactly what ran.
- Before every commit and push, run `python scripts/check_private_files.py`. Inspect staged paths
  with `git diff --cached --name-only`; an ignored file is not proof that it was never force-added.
- Never commit or upload `.codex/`, `.agents/`, real `.env` files, auth/session/history stores,
  credentials, tokens, API keys, private keys, cloud service-account files, personal caches, or
  generated data containing restricted information. This applies to every branch and the full Git
  history, not only `main`.
- Only `.env.example`-style templates with obvious placeholders may be tracked. Examples must never
  contain a usable endpoint credential, account token, or personal secret.
- If private material is staged or committed, stop. Do not push. Remove it from the index and, if it
  entered any commit, rotate the credential and clean the affected history before continuing.

## Code conventions

Match the surrounding code. Observed and expected:

- `from __future__ import annotations` at the top of every module.
- SQLAlchemy 2.0 typed style: `Mapped[...]` with `mapped_column`. Pydantic v2 with
  `ConfigDict(from_attributes=True)` for response models.
- API handlers are thin and directly callable — tests import them from `genomeos.api` and call
  them with a session rather than going through HTTP. Keep them that way.
- Test fixtures are tiny, checked in under `tests/fixtures/`, and readable by eye.
- Module docstrings cite the design section they implement.
- Comment density, naming, and idiom should be indistinguishable from the file you are editing.

## Data and access terms

These are hard constraints, not preferences:

- **All of Us data may inform models but may never be served by our backend** — it cannot leave
  the Researcher Workbench.
- **Derived surfaces from indigenous-population panels are publishable, on conditions**
  ([#66 decision](https://github.com/genomeOS/genomeOS/issues/66#issuecomment-5565166083)).
  Fitted surfaces derived from HGDP, SGDP, AADR and AFND may be published and redistributed only
  with source attribution and Biocultural Notices preserved, model outputs identified as estimates
  rather than observations, and every explicit redistribution restriction honoured. CARE is part
  of the provenance and responsible-use framework, not by itself a publication veto. Source terms
  still bind: a panel whose access terms limit use, such as controlled access restricted to
  population-history research, cannot be published as a derived surface (see the follow-up on #66
  and #3 §H).
- Registry entries carry provenance and a Biocultural Notice field, per the CARE Principles.
  Never drop these columns for convenience.
- Check and record source terms before promotion. A completed check that finds no explicit licence
  or restriction is `no_restriction_found` and is not a blocker; missing due diligence remains
  `not_checked`. Explicit restrictions are binding. gnomAD is CC0, but its bundled SpliceAI
  annotations are CC BY-NC.

### Non-commercial data must be marked, not refused

genomeOS **may** publish data under a non-commercial licence. The condition is that every restricted
field is declared, so that if a commercial component of this project ever exists, one command lists
everything that has to come out. Full rules in
[`docs/non-commercial-data.md`](docs/non-commercial-data.md).

- Restrictions are **field-level, not source-level**. DeepMind carves the AlphaGenome AVI Score out
  for commercial use while leaving the AVI Score Feature Breakdown non-commercial; gnomAD is CC0
  while its bundled SpliceAI annotations are CC BY-NC. Tagging a whole source is wrong in both
  directions.
- Every external resource in the publish allowlist carries a `commercial_use` block naming its
  `finding` and its `restricted_fields`. The exporter refuses a missing or self-contradictory one.
- `KNOWN_NON_COMMERCIAL_FIELDS` in `genomeos/publication/commercial_use.py` (re-exported by
  `scripts/export_atlas_web.py`) is a tripwire: a field already known to be restricted may ship
  **marked**, and may never ship **unmarked**. Never delete an entry to make an export pass.
- `not_checked` is publishable and stays honest. Refusing it would push a contributor to invent a
  licence finding, which the publication-evidence safeguards above forbid. The gate lists unchecked
  sources as unresolved instead.
- Mark the code with a `NON-COMMERCIAL:` comment so `grep -rn "NON-COMMERCIAL:"` finds every site,
  and label the issue or PR `licence:non-commercial`.

## Working the board

- Every issue carries `type:*`, `P*:` (sub-project), `skill:*`, and `priority:*` labels.
  Conventions in [`docs/board-conventions.md`](docs/board-conventions.md).
- **Status `Ready` means fully specified and unblocked — take it without asking.**
- `wants-expert-review` means an agent implements it and a domain expert should review after.
  Implement it, and say explicitly in the PR what an expert should check.
- `needs-human-decision` means a person must commit on the project's behalf. **Do not decide it
  yourself** — surface the options and stop.
- Priority is derived from the dependency graph, not enthusiasm. `critical` blocks other work or
  *is* the definition of done.

## Pull requests

**Every change to this repository goes through a pull request — code, docs, config, all of it.
Nothing is committed directly to `main`.**

- **Branch, push, open a PR.** One PR per task or coherent unit of work.
- **State the issues the PR closes explicitly, repeating the keyword for each one:**
  `Closes #14, closes #15, closes #16`. This is GitHub's documented syntax — a bare comma list
  like `Closes #14, #15` links only #14 in the PR's linked-issues panel.
- **Put a `closes #N` in the commit message too**, on the commit that does the work. This is the
  more reliable half: a squash merge concatenates the commit messages, so per-commit keywords
  reach the merge commit even when the PR body's linking was incomplete. One commit per issue
  makes this automatic.
- If a PR *advances* an issue without finishing it, say so in words instead, so it is not
  auto-closed.
- Say which design sections you implemented.
- State what you verified and how. If a test fails or you skipped part of the scope, say so
  plainly with the output — an unverified claim of completion is worse than an honest partial.
- **Show the map.** Once a change affects something renderable — observations, a surface, a
  mask, a burden layer — put a figure in the PR or issue rather than describing it. Generate it
  with a script under `scripts/plot_*.py`, commit the PNG under `docs/figures/`, and embed it
  with a raw URL (`https://raw.githubusercontent.com/genomeOS/genomeOS/main/docs/figures/...`).
  A committed figure is reviewable, diffable and regenerable; a pasted screenshot is none of those.
- **Review figures obey the same invariants as the product.** Never draw a fitted surface and
  measured observations as one layer (§4), always show where there is no data rather than
  leaving it blank, and check the colour ramp reads low-to-high without the legend — a reversed
  ramp inverts the meaning of the map for anyone who only glances at it.
- Do not widen scope silently. If you find a real problem outside your task, **open an issue**
  and keep going on the task you were given.
- Commit messages: `type: summary` (`docs:`, `feat:`, `fix:`, `chore:`, `ci:`), imperative mood.
- Closing a PR closes its issue and the board automation routes the status: closed as *completed*
  → `Done`, closed as *not planned* → `Not planned`, reopened → `In progress`. Close issues with
  the right reason so the board stays truthful.

## Definition of done

For the Atlas, correctness means **reproducing published science**, not producing plausible
output. Golden tests 1–3 (HbS parity, G6PD parity, carrier-screening parity) gate publication of
every other variant's burden layer (§8). Never weaken a golden test to make a build pass; if it
fails, the pipeline is wrong.
