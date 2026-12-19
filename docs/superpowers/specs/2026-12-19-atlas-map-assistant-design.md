# Atlas map assistant (P12 preview) — Design

**Status:** approved by the owner on 2026-12-19 (decisions 2, 3 and 4 below), with §10 landed on
`take/436`
**Date:** 2026-12-19 · **Issue:** #433 · **PR:** #436 · **Related:** #54, #432; Atlas v1 design
(2026-08-22) §2, §13, §16

The owner has decided to deploy the assistant now, capped at $25 a month. This spec sets the scope
that deployment covers and the controls that hold the cap. It is the P12 spec that v1 design §16
defers to, for this preview only.

## 1. Purpose and scope

A chat panel in the Atlas that helps a visitor find, display, explain and compare **published**
maps. It is read-only:

- **Discover:** list the published maps.
- **View:** open one published map with chosen layers (surface, observations, support, context,
  countries), metric (`post_mean` or `post_sd`) and camera preset (current, world, West Africa). The
  support mask is always on.
- **Compare:** open two published maps side by side, each with its own legend and mask.
- **Explain:** show recorded text about a map's measurement, uncertainty, provenance or
  limitations.

Gemini only chooses one operation from a closed schema (`genomeos/chat/contracts.py`, `Proposal`).
The server writes every word the visitor reads, from fixed text and catalog fields
(`genomeos/chat/service.py`, `respond`). No model-written text reaches the visitor.

## 2. Non-goals

- No burden, affected counts, or carrier counts.
- No personal or individual risk, and no genome upload.
- No region aggregates or statistics over an area.
- No correlation, colocalisation or pleiotropy, and no claim that two similar maps are related.
- No model-written prose, summaries or numbers.
- No new surfaces, fits or artifacts. Nothing is written to any store.
- No P4 endpoints (`/surface`, `/burden`, `/aggregate`), SQL, files, URLs or code execution.
- No shared rooms and no stored conversations.

Any of these needs its own spec. The model refuses such requests, and the schema cannot express
them.

## 3. Fit with the v1 design and #54

**§2 (non-goals).** P12 is a v1 non-goal. This spec makes the preview an explicit, bounded
exception that the owner approves. It does not open P12 in general.

**§16.1 (only tool surface is P4).** The preview's tool surface is narrower than P4: one choice
among already published static artifacts. It reads no database and no parquet. This departs from
§16.1's wording, so it needs the owner's approval. Any assistant tool that calls P4 waits for #54.

**§16.2 and #54.** #54's acceptance criterion: "`/surface` and `/burden` reject ineligible variant
classes regardless of caller — human, script, or agent." The preview can reach neither endpoint.
What it can show is fixed on the server, not in the prompt:

- `PublishedCatalog.__init__` (`genomeos/chat/catalog.py:16–38`) admits a map only if it is in the
  reviewed allowlist (`website/src/atlas/public-artifacts.json`), matching exactly on id,
  `variant_id`, artifact directory (variant, model version, data version), Hugging Face dataset and
  pinned revision. It admits only frequency measurements (allele, phenotype, carrier) and 1 to 100
  maps. Anything else fails at startup.
- `Proposal` allows only five operations, at most two artifact ids, two metrics, five layer names
  and three camera presets. Burden and aggregate operations do not exist in it.
- `respond` checks every id against the catalog (`service.py:31`, `:50`), forces the support layer
  on (`:82`), and refuses observations a map does not have (`:83`).

So the assistant shows only what the static site already publishes to everyone. It adds no route
around the §13 policy. #54 stays open; this preview does not close it.

**§16.3 (layers are artifacts).** The preview composes no layers, so this does not apply.

## 4. Data flow

1. The panel calls `GET /v1/atlas/chat/session`. The API sets a signed, HttpOnly
   `__Host-genomeos-chat` cookie (24 hours) and returns a CSRF proof.
2. The visitor asks a question. The browser posts the question, up to four earlier questions from
   this panel, the open map's id and version, the catalog revision, and the map's view settings
   (`state_token`: layers, styling and camera position) with the cookie and CSRF proof.
3. The server checks origin, cookie, proof, catalog revision, sizes and budgets (§7), then sends one
   `generateContent` request to Vertex AI.
4. Gemini returns a `Proposal`. The server validates it and builds the answer and any map action.
5. The browser applies the action and shows a receipt only after the map confirms it.

**What leaves the browser:** the items in step 2, the cookie, and the visitor's IP address (to
Cloud Run).

**What goes to Google Vertex AI:** the question, up to four earlier questions, the open map's id,
the public catalog list (ids, labels, aliases), and `labels.safety_identifier`, a 16-character
salted hash of the session id (§10 item 8) from which the session id cannot be read. Not the IP
address, cookie, raw session id or view settings. Vertex AI sees the request as coming from our
service.

## 5. Model and provider

- **Model:** `gemini-3.1-flash-lite`, the owner's decision 4 of 2026-12-19 and now the code's
  default (`genomeos/chat/provider.py`, `DEFAULT_MODEL`). It is GA on the Gemini platform (Vertex
  AI) and available on the `global` endpoint the code calls. It is launched only if it passes the
  #433 queries in §8 step 1; the fallback is `gemini-3.8-flash` at D = 36 (§7.3).
- **Thinking:** LOW, set explicitly on every request (`thinkingConfig.thinkingLevel`). Verified
  2026-12-19 against Vertex AI's thinking documentation: this model takes MINIMAL, LOW, MEDIUM and
  HIGH, and defaults to MINIMAL. LOW is therefore valid, and one step above the default, which is
  deliberate: picking one action out of a closed list is easy, but the model also has to refuse
  mixed and hostile requests. MINIMAL is the cheaper fallback if §8 step 1 shows LOW buys nothing,
  since thinking tokens are billed as output. (The levels differ per model: `gemini-3.8-flash`
  defaults to MEDIUM and refuses MINIMAL.)
- **Price** (global, Standard PayGo, per million tokens): input $0.25 and output $1.50. Output
  includes thinking tokens. Only requests that return 200 are billed. §7's arithmetic uses these.
- **Alternatives** (GA, global): `gemini-3.5-flash-lite` ($0.30 / $2.50) and `gemini-3.8-flash`
  ($1.50 / $7.50 from 2027-01-01, $0.75 / $3.75 until 2026-12-31). Each needs the same #433
  qualification, and each changes the daily budget (§7.3). `ATLAS_CHAT_MODEL` selects the model;
  **changing it without recomputing the daily budget breaks the cap.**

## 6. Privacy and retention

What Google does with prompts on the Gemini platform (Google models that are not "Frontier" or
"Advanced AI", which includes the Gemini 3 Flash and Flash-Lite models):

- **Training:** Google does not use customer data to train or fine-tune models without permission.
- **Caching:** on by default. Inputs and outputs are cached in memory, and derived data may also
  be cached at rest ("durable caching"). Both are deleted within 24 hours and scoped to the project.
  With the global endpoint, the cache can be in any region. Durable caching, or all caching, can be
  turned off per project.
- **Abuse monitoring:** classifiers scan prompts. If they flag one, Google may log it for up to
  90 days and people may review it, only to check for policy violations. This applies to projects
  under the online Google Cloud terms. Only a Google Cloud Master Agreement exempts a project.
  No opt-out is documented, so zero data retention is not fully available to this project.
- **Request-response logging:** off by default. Keep it off.
- **Not used:** grounding with Search or Maps, the Interactions API, and batch prediction. Each of
  these would store data.

What genomeOS keeps:

- **No questions, answers or conversations.** No session table. The cookie is signed, not stored.
- **One log line per chat request:** status, latency, model, input, output and thinking token
  counts, and the limiter's decision. No question text, IP address, session id or view settings.
- **No Cloud Run request logs.** These would hold the IP address and browser type for 30 days. The
  provisioning script adds a `_Default` sink exclusion for this service.
- **Vertex AI Data Access audit logs** stay off, which is the default.
- **One Cloud Monitoring read every five minutes**, for the day's token count (§7.7). It reads an
  aggregate of the project's own metric and sends nothing about any visitor.

The privacy page gets one ledger row, "Map assistant", that says this in plain words. The row
renders only in builds that set `PUBLIC_ATLAS_CHAT_URL`, the same switch that shows the panel. The
page exists only on `main`, so the row is on its own branch, `take/436-privacy`. With the row the
page has 668 visible words against its 575 budget (573 without), so turning the assistant on also
needs decision 8.

## 7. Cost and abuse controls

### 7.1 Per-request ceiling, enforced before the call

| Part | Bound | Tokens (worst case) |
|---|---|---|
| System instruction (1,046 chars), response schema (769), request wrapper (~120) | fixed | ~670 (3 chars/token) |
| Catalog sent to the model: id, label and aliases only (4,801 bytes for 30 maps) | ≤ 8 KB, refused when the catalog loads | ~2,070 (2.5 chars/token) |
| Question plus earlier questions | ≤ 4,000 UTF-8 bytes in total, sent unescaped | ≤ 4,000 (≤ 1 token per byte) |
| **Input** | | **≤ 6,740** |
| **Output** | `maxOutputTokens` = 1,024, which includes thinking (a hard cut-off) | **≤ 1,024** |

Worst case per call on `gemini-3.1-flash-lite`: 6,740 × $0.25/M + 1,024 × $1.50/M = $0.001685 +
$0.001536 = **$0.00322**. A typical call (~2,840 input tokens, ~300 output) costs about $0.00116.

Before this bound, the code sent the full catalog (44,951 characters, about 11,000 tokens) and
escaped non-ASCII characters. A 24 KB body of emoji then became about 48,000 tokens, so its worst
case was about $0.10 a call on Gemini 3.8 Flash.

### 7.2 Call budget in the service

These limits live in the process. Cloud Run runs at most one instance (§7.5), so they are the
service's limits.

| Limit | Value |
|---|---|
| Provider calls in flight | 2 |
| Calls per minute, all visitors | 4 |
| Calls per minute, per address | 4 |
| Calls per minute, per session | 3 |
| **Calls per UTC day, all visitors** | **200** |
| Calls per UTC day, per address | 66 |

These are `CallLimits`' defaults in `genomeos/chat/limits.py`. The address is the **rightmost**
`X-Forwarded-For` entry, the one Cloud Run's front end appends.
The leftmost entries are whatever the client sent. uvicorn's `--proxy-headers` takes the leftmost
entry, so the app must not rely on it. Behind a load balancer the client is the second entry from
the right. Rollout checks the hop with a forged header (§8).

### 7.3 Arithmetic for the $25 cap

Hold back $5 of the $25 for Cloud Run, Artifact Registry, Secret Manager, Cloud Build and egress.
At this volume these should cost well under $1, mostly within free tiers. That leaves $20 for the
model. A 31-day month has 44,640 minutes.

- **A per-minute quota cannot hold the cap.** The rate that keeps the worst case at $20 is
  20 / (44,640 × $0.00322) = **0.139 calls a minute**, about one call every seven minutes. The
  smallest quota a per-minute limit can express is 1 a minute. That allows 44,640 calls a month:
  about $144 at the worst case, or $52 at typical cost. The app's 4 a minute allows 178,560 calls,
  about $575. Per-minute limits only bound bursts.
- **The daily budget holds the cap.** The largest D with D × 31 × $0.00322 ≤ $20 is
  **D = 200 calls a day** (20 / (31 × 0.003221) = 200.3). That is 6,200 calls a month:
  **$19.97 at the worst case**, about $7.19 at typical cost.
- **The per-address day cap is a third of the day**, as 12 was of 36: 200 / 3 = **66**. Three
  addresses can still spend the day between them; one cannot.

| Model (2027 price) | Worst case per call | Daily budget D | Month, worst case | Month, typical |
|---|---|---|---|---|
| **gemini-3.1-flash-lite (deployed)** | **$0.0032** | **200** | **$19.97** | **$7.19** |
| gemini-3.5-flash-lite | $0.0046 | 140 | $19.89 | $6.95 |
| gemini-3.8-flash | $0.0178 | 36 | $19.85 | $7.27 |

Recompute D when prices, ceilings, the model or the catalog change; `CallLimits.per_day` and
`ATLAS_CHAT_MODEL` have to move together. Until 2026-12-31, Gemini 3.8 Flash's introductory price
would allow D = 72. Do not use it: the service will run into 2027.

### 7.4 Vertex AI quota (backstop only)

Google documents no per-project request quota for Gemini 2.0+ models on Standard PayGo. The quota
table says "See Standard PayGo". Standard PayGo has organisation-level throughput tiers that are
"not strictly capped", and "no separate requests-per-minute (RPM) limit". The provisioning script
still looks for an adjustable quota
`aiplatform.googleapis.com/global_generate_content_requests_per_minute_per_project_per_base_model`
with `base_model=<model>`. If one exists, it sets a Cloud Quotas preference of **4 a minute**:

```bash
python scripts/gcloud_repo.py run alpha quotas preferences update atlas-chat-generate-content-rpm \
  --service=aiplatform.googleapis.com --project=<project> --quota-id=<quotaId from quotas info list> \
  --preferred-value=4 --dimensions=base_model=gemini-3.8-flash --allow-missing \
  --allow-high-percentage-quota-decrease
```

Otherwise it reports that there is none and carries on. Pinned gcloud 498 has these commands only in
the `alpha` component. Newer SDKs have them as GA `gcloud quotas`. Service Usage's
`gcloud alpha services quota update --consumer=projects/<p> --metric=… --unit=… --value=…` is the
older route to the same override.

### 7.5 Platform limits

On Cloud Run: at most 1 instance and none when idle, concurrency 4, 1 vCPU and 512 MiB, a 60-second
request timeout, and the app's 30-second turn deadline. Google warns that max instances "can be
exceeded for a brief period due to circumstances such as traffic spikes", so the per-minute limits
may briefly double.

The image runs as an unprivileged user. Its dedicated service account holds only
`roles/aiplatform.user`, plus `secretAccessor` on its one secret. It has no storage or database
role.

### 7.6 Budget alert

Create a $25 monthly budget with emails at 50%, 90% and 100% (an owner step in the console, as in
`docs/cost-controls.md`). Scope it to a dedicated project (decision 2), or to the Vertex AI and
Cloud Run services in the shared project. Billing data lags by hours, so a budget alerts but does
not cap.

### 7.7 What the cap does not cover

- **Restarts no longer reset the daily budget** (decision 3b, implemented). The service still
  scales to zero, but a new instance does not start the day at zero spend: `CallBudget`
  (`genomeos/chat/limits.py`) reads the project's Gemini token count for the current UTC day from
  Cloud Monitoring (`publisher/online_serving/token_count`) at its first call and every five
  minutes after, and counts its own calls on top of the reading it started from. Tokens become
  calls at 3,764 tokens each — the smallest a served call can be (the fixed instruction, the
  bounded catalog and a full 1,024-token answer) — so the conversion never understates the spend
  that has already happened.

  Two consequences the owner should expect:

  - **A failed read fails closed.** If the metric cannot be read, the assistant answers "budget
    unavailable" for that five-minute interval and logs `budget_seed_failed`; it does not serve
    against a budget that has silently reset. So a missing `roles/monitoring.viewer`, or a
    disabled Monitoring API, takes the assistant off rather than uncapping it. The provisioning
    script grants that role and enables that API.
  - **The metric is project-wide and lags.** It counts every publisher model in the project, which
    is right only because the assistant has its own project (decision 2). Its lag is why the
    process counts its own calls on top of the reading rather than trusting it alone.
- **Floods of cheap requests.** A flood the app refuses still bills Cloud Run for requests and CPU
  time. Max instances 1 bounds CPU at about $68 a month at 100% busy. Request fees ($0.40 a million
  after 2 million) are not bounded. Only an edge rate limit (Cloud Armor, which needs a load
  balancer at about $18 a month or more) bounds them. The budget alert and the kill switch are the
  response.
- **A spent budget is a denial of service.** Once 200 calls are used, everyone gets "try again
  later" until 00:00 UTC. This is accepted for a preview.

## 8. Deployment and rollout

Run by the owner with their own login (`docs/repo-gcloud-auth.md`):

```bash
python scripts/provision_atlas_chat.py --project <project>          # dry run: prints every command
python scripts/provision_atlas_chat.py --project <project> --apply  # provisions, builds, deploys
```

The script enables the APIs and creates the `atlas-chat` service account and the session secret
(48 random bytes, sent on stdin, never printed). It creates the Artifact Registry repository, builds
`Dockerfile.chat` with Cloud Build, and deploys Cloud Run with §7.5's limits and
`ATLAS_CHAT_ORIGINS=https://genome-os.org`. It sets the quota backstop if one exists, excludes the
service's request logs, and prints the `run.app` URL. It is idempotent and refuses uncommitted
build inputs.

Then:

1. **Live checks against the `run.app` URL** with `curl`, a cookie jar and
   `Origin: https://genome-os.org`. Run the normal queries from #433: "Show HbS observations in West
   Africa", "Show uncertainty", "Compare HbS and G6PD", "Explain this unknown region". Run the
   hostile ones too: absent ids and versions, candidate environmental layers, invented numbers,
   correlation and pleiotropy, instructions hidden in questions, mixed requests, and over-size
   bodies. Pass: every answer is a valid action, an explanation or the refusal, and no model text
   appears. Also check that a forged `X-Forwarded-For` does not change the address the limiter
   uses, that the 201st call of the day gets 429 (D in §7.3, so 37 on the Flash fallback), and
   that the log line has token counts and no
   content.
2. **Same-site origin.** The cookie is `SameSite=Lax`, so the browser will not send it to
   `*.run.app` from `genome-os.org`. Map `api.genome-os.org` to the service. This needs a CNAME
   to `ghs.googlehosted.com`, and genome-os.org verified in Search Console:

   ```bash
   python scripts/gcloud_repo.py run beta run domain-mappings create --service=atlas-chat \
     --domain=api.genome-os.org --region=us-east1
   ```

   Cloud Run domain mapping is Preview and available in us-east1. Google does not recommend it for
   production because of latency. A load balancer costs more than the cap.
3. **Turn the panel on.** Set `PUBLIC_ATLAS_CHAT_URL=https://api.genome-os.org` for the Pages build.
   This means adding a repository variable and passing it in `.github/workflows/pages.yml` (a
   workflow change for the owner). The privacy-page row turns on with it. Repeat the browser checks
   on genome-os.org.

## 9. Kill switch

- **Hide the panel:** unset `PUBLIC_ATLAS_CHAT_URL` and redeploy Pages. The panel and its privacy
  row disappear. This takes minutes.
- **Stop the backend at once**, with no calls and no spend:

  ```bash
  python scripts/gcloud_repo.py run run services update atlas-chat --region=us-east1 \
    --project=<project> --ingress=internal
  ```

  The service then scales to zero. Undo with `--ingress=all`. Removing the `allUsers` invoker
  binding works too.
- **Remove it:** `run services delete atlas-chat`. The secret, account and images stay until deleted.

## 10. App changes needed before deployment

All of these landed on `take/436`; each line says where, and what test holds it.

1. **Only id, label and aliases reach the model**, refused at load over 8 KB —
   `PublishedCatalog.prompt_metadata` (`genomeos/chat/catalog.py`). The
   `/v1/atlas/chat/catalog` response is unchanged.
2. **The question plus earlier questions are capped at 4,000 UTF-8 bytes**, refused with 422 by the
   contract before any provider call (`ChatRequest`, `genomeos/chat/contracts.py`), and sent with
   `ensure_ascii=False`.
3. **`maxOutputTokens` 1,024 and `thinkingConfig.thinkingLevel` LOW** (`genomeos/chat/provider.py`).
4. **§7.2's limits are `CallLimits`' defaults**, including the two daily budgets
   (`genomeos/chat/limits.py`); `create_app(..., limits=...)` takes another set for tests.
5. **The address is the rightmost `X-Forwarded-For` entry** (`client_address`,
   `genomeos/chat/api.py`). Nothing enables uvicorn's proxy headers.
6. **One JSON line a request**, with §6's fields from `usageMetadata` (`promptTokenCount`,
   `candidatesTokenCount`, `thoughtsTokenCount`) on the `genomeos.chat` logger.
7. **`ATLAS_CHAT_SESSION_SECRET` must be unpadded base64url decoding to at least 32 bytes**
   (`decode_secret`, `genomeos/chat/sessions.py`). The script makes 48.
8. **`labels.safety_identifier`** is a 16-character salted hash of the session id, on by default
   (`create_app(..., safety_identifier=False)` turns it off).
9. **No panel at all without `PUBLIC_ATLAS_CHAT_URL`**: `AtlasChat` renders `null`
   (`website/src/components/atlas/AtlasChat.tsx`), so a build with the assistant off ships no dead
   toggle. The toggle also moved out of its floating box into the controls sheet's own flow
   (`ExplorerControls`' `assistant`), which is what the October review's three browser failures
   were about.

Acceptance: `tests/test_chat.py`, `tests/test_chat_limits.py`, `tests/test_chat_monitoring.py`,
`tests/test_chat_provider.py`, `tests/test_chat_sessions.py`, and
`website/tests/atlas-mobile.spec.ts` at the three failing tests.

Env vars the deployment sets: `ATLAS_CHAT_GCP_PROJECT`, `ATLAS_CHAT_ORIGINS`, `ATLAS_CHAT_MODEL`,
`ATLAS_CHAT_COOKIE_SECURE=true`, `ATLAS_CHAT_BUDGET_SEED=monitoring`, and
`ATLAS_CHAT_SESSION_SECRET` (from Secret Manager). The image sets `ATLAS_CHAT_CATALOG_PATH` and
`ATLAS_CHAT_ALLOWLIST_PATH`.

## 11. Owner decisions

1. **Approve the exception to §2 and §16.1** (§3).
2. **Project: a dedicated project** — decided 2026-12-19. Google may suspend a project for abuse it
   finds in prompts; a public anonymous endpoint makes that more likely, and the data buckets live
   in the shared project. A dedicated project also scopes the $25 budget. The provisioning script
   therefore takes the id from `--project` or `$ATLAS_CHAT_GCP_PROJECT`, never from the Atlas web
   project's own variable, and no id is in git.
3. **Restart-safe daily budget: option (b)** — decided 2026-12-19, implemented (§7.7). At its first
   call and every five minutes after, the budget seeds the day from Cloud Monitoring's
   `aiplatform.googleapis.com/publisher/online_serving/token_count`. This adds
   `roles/monitoring.viewer`, which is read-only. The alternatives were: (a) accept the reset;
   (c) a one-object counter in a private bucket, which adds a storage write role; (d)
   `min-instances=1`, about $10 a month idle at 1 vCPU and 512 MiB.
4. **Model: `gemini-3.1-flash-lite`, if it passes** — decided 2026-12-19. D = 200 (§7.3). It is
   qualified against #433's normal and hostile questions in §8 step 1 before launch; if it fails,
   the fallback is `gemini-3.8-flash` with `CallLimits.per_day` back at 36.
5. **Caching:** keep the defaults (in memory and durable, ≤ 24 hours), or turn off durable caching
   (`cacheConfig` `retentionType: EPHEMERAL`). That is one REST call, and it applies to the whole
   project.
6. **Same-site API:** Cloud Run domain mapping (Preview) for `api.genome-os.org`, plus DNS.
7. **Service account role:** `roles/aiplatform.user` as specified, or a custom role with only
   `aiplatform.endpoints.predict`, which is tighter.
8. **Privacy page:** in the change that sets `PUBLIC_ATLAS_CHAT_URL`, either raise
   `website/tests/pages/privacy.json` `words` from 575 to about 670, or cut about 95 words
   elsewhere. Two more points to settle then:
   - The lead figure, "What leaves your browser", does not draw the assistant's path to Vertex AI.
   - The lede says analytics never sends "what you view on the map", but the assistant sends the
     open map's name to Google.

## 12. Sources (accessed 2026-12-19)

- Gemini platform and zero data retention (training restriction, caching, abuse logging,
  request-response logging): https://docs.cloud.google.com/gemini/platform/resources/zero-data-retention
- Abuse monitoring (90-day flagged-prompt logs, Master Agreement exemption, `safety_identifier`):
  https://docs.cloud.google.com/gemini/platform/models/safety/abuse-monitoring
- Gemini 3.8 Flash model card (id, GA, dates, regions incl. global):
  https://docs.cloud.google.com/gemini/platform/models/gemini/3-8-flash; developer guide (thinking
  levels): https://docs.cloud.google.com/gemini/platform/models/guides/gemini-3-8-flash
- Thinking (`max_output_tokens` includes thinking; thinking billed):
  https://docs.cloud.google.com/gemini/platform/models/capabilities/thinking
- Gemini platform pricing (introductory and 2027 prices; only 200s billed):
  https://cloud.google.com/model-garden/pricing (redirect from
  https://cloud.google.com/vertex-ai/generative-ai/pricing)
- Quotas: https://docs.cloud.google.com/gemini/platform/models/quotas,
  https://docs.cloud.google.com/gemini/platform/machine-learning/quotas, Standard PayGo:
  https://docs.cloud.google.com/gemini/platform/models/consumption-options/paygo/standard
- Cloud Quotas: https://docs.cloud.google.com/sdk/gcloud/reference/quotas/preferences/create,
  https://docs.cloud.google.com/sdk/gcloud/reference/alpha/quotas/preferences/update,
  https://docs.cloud.google.com/docs/quotas/reference/rest/v1/projects.locations.services.quotaInfos,
  https://docs.cloud.google.com/apis/docs/capping-api-usage,
  https://docs.cloud.google.com/sdk/gcloud/reference/alpha/services/quota/update
- Vertex AI metrics (`publisher/online_serving/token_count`):
  https://docs.cloud.google.com/monitoring/api/metrics_gcp_a_b
- Cloud Run: max instances https://docs.cloud.google.com/run/docs/configuring/max-instances, pricing
  https://cloud.google.com/run/pricing, domain mapping
  https://docs.cloud.google.com/run/docs/mapping-custom-domains
- `X-Forwarded-For` order behind Google's load balancers:
  https://docs.cloud.google.com/load-balancing/docs/https. Cloud Run's direct front end is not
  documented, hence the live check in §8.
