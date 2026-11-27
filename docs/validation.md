# Verification record

## Assistant latency investigation (2026-11-27)

- A live read-only probe with `gemini-3.8-flash` confirmed four successful provider
  calls followed by a provider 504 in the SQL checker after 18.17 seconds. The
  request failed after 37.69 seconds. The API key was accepted for the preceding
  calls; the error was not a key-rejection response.
- The implementation now supplies the static schema catalog directly and combines
  independent SQL checking with execution in one guarded tool. The normal path
  requires four provider calls instead of seven, while retaining deterministic
  SQL checks, the dedicated reader, and current-turn evidence validation.
- Gemini 3+ reasoning effort is set to low. Provider calls get thirty seconds,
  with no SDK retries, within the unchanged sixty-second turn deadline. Timeouts
  and rate/quota failures have specific sanitized HTTP responses and safe timing logs.
- Deployment and live timing validation of this change are pending: Codex's
  automatic approval reviewer reached its usage limit before the verification
  command could run. The existing running backend still uses the previous image.
- **66 local SQL/policy/error-classification checks passed**, with 19 async/API
  cases excluded from this sandbox-only selection. Ruff lint/format and whitespace
  checks passed. Full agent/HTTP/database regressions remain pending alongside
  live deployment verification; this result does not claim those checks passed.

## Dashboard Q&A assistant verification (2026-11-27)

- **164 platform tests passed**, with 19 E2E/optional legacy-ML cases deselected,
  using `pytest -q -m 'not e2e and not ml'` and a disposable
  `technocraft_test_assistant` database. Existing detection/Feast parity and
  profiling tests are included. Three pre-existing library deprecation/optional
  feature warnings remain.
- The focused assistant selection passed **82 tests**, covering the real LangChain
  tool loop, multilingual refusal gates, bounded context, auth, malicious SQL,
  non-owner privileges, exact decimals, output limits, savepoints, statement
  timeouts, completed-run snapshot isolation and HTTP-to-PostgreSQL execution.
  The final exact-amount assertion also passed against the existing dashboard API.
- The existing frontend/ML-source restricted-wording check passed. The initial
  unrestricted non-E2E run was stopped during an unrelated legacy forecasting
  check; that optional module is excluded from the platform result above.
- Ruff lint/format, whitespace validation, frontend ESLint/production build,
  Compose configuration validation and nginx configuration syntax passed.
- Playwright browser checks used mocked API responses at **1440×960** and
  **390×844**. Results, expandable SQL/freshness, independent chat scope, follow-up
  context, navigation, reload/reset/sign-out behavior and safe refusal rendering passed.
  Desktop/mobile screenshots were inspected. No generated HTML is executed.
- No Gemini key was configured, so live-provider answer quality and provider-side
  credential validation were not exercised. The feature remains disabled by
  default; configuration is documented in [assistant.md](assistant.md).
- Official CSVs and saved prediction/model artifacts are unchanged. The optional
  legacy tests' generated files were restored after that run.

## Live detection verification (2026-11-27)

- The complete non-E2E, non-legacy-ML suite passed **76 tests** in 513.74 seconds.
  Three additional regression cases passed in focused runs after the final fixes:
  mixed timestamp precision, child termination on lease loss, and supervisor exit
  after a broken lease connection. The quarantined-input receipt case was also
  rerun with an actual operational rejection. This covers all 79 current tests in
  that selection, including the existing profiling tests.
- Final feature/model parity was repeated after the ISO timestamp fix: **2 tests
  passed in 251.56 seconds**. All official training features, nulls and dtypes match
  the original builder through actual Feast historical retrieval. The original CSV
  entry point and Feast inference path have identical daily decisions, episode
  assignments, signals, criticalities and explanations, with score tolerance `1e-9`.
- The real CDC E2E test passed in **467.16 seconds**, using a disposable
  `technocraft_e2e*` database and separate Kafka namespace. It checks backfill,
  hard restart, replay, live profiling, and an automatically supervised detection
  run followed by a second successful run for a late closed-day arrival.
  Commit-to-Feast times were **1.039–1.858 seconds** in that run.
- **16 legacy detection/ML checks passed** in 271.12 seconds, including
  determinism, grounded explanations, privacy, public holidays, cold starts,
  Shapley attribution and held-out-label invariance. Two forecast-dependent
  checks were deselected because this worker disables forecasting. The initial
  unrestricted run was stopped at the forecast API check after nine passes;
  all generated test artifacts were confined to `/tmp`.
- Runtime, profiling, detection and frontend images built. The local detector
  completed through **26 November 2026** and the activated API reports `current`
  with **74 episodes**. Authenticated web-proxy checks returned HTTP 200 for
  status, transaction inclusion, model metadata, episode details/explanations,
  profiling and operational feature schema; unauthenticated detection status is 401.
- Ruff, whitespace checks, frontend ESLint and the production build passed.
  Browser access was unavailable, so interactive layout was not visually verified.
- Official CSVs, prediction output, saved artifacts and `AGENTS.md` are unchanged.
  Detector/model/systemic/deep/threshold/explanation algorithms are unchanged;
  model edits are limited to input transport, explicit calendar end and optional
  suppression of file writes. Runtime forecasting is disabled.

## Merchant profiling verification (2026-11-27)

- **67 backend tests passed** with the locked `profiling` extra; the unrelated
  optional AI-engine suite was skipped and the separate E2E case deselected.
  Coverage includes exact-value live aggregation, local-day boundaries, partial
  days, late arrivals, duplicates/replays, version isolation, history eligibility,
  normalized/shifted patterns, deterministic DTW grouping, insufficient diversity,
  snapshot pagination/authentication/privacy, RLS access, repeatable bootstrap,
  rollback on publication failure, lost leases, and overlapping worker prevention.
- The separate **E2E test passed in 182.93 seconds**, using only its disposable
  `technocraft_e2e_profiling` database and isolated CDC/Kafka namespace. A second
  transaction for the same merchant changed its live profile before membership
  refreshed; another profiling cycle published a newer snapshot, then skipped
  unchanged input. Worker restart and full replay preserved canonical counts.
  Commit-to-Feast latencies were 0.415–1.222 seconds.
- `npm run lint`, `npm run build`, Ruff checks/format checks, and whitespace
  validation passed. Browser access was unavailable in this session, so visual
  layout and interactive browser behavior were not manually verified.
- A read-only fit on the existing 35 canonical merchants selected three groups
  of 11, 9, and 15 over 25 September–24 October 2026. DTW silhouette was 0.0453;
  group separation is modest and the console exposes the score for inspection.
  Profiles are descriptive activity groups, independent of anomaly predictions.
- Runtime and profiling Docker targets built successfully. The local backend
  returned HTTP 200 for health, profiling overview, pinned group detail, and a
  live merchant profile with 30 daily points. The profiling worker published
  three groups for all 35 merchants, and overview freshness reported `current`.
  Container entrypoints skip package synchronization, keeping startup offline.
- The final frontend served `/profiling` with HTTP 200. Its `/api` proxy returned
  401 without a credential and 200 with the existing operator token. Group detail,
  30-point live profiles, persisted membership links, and the configured 300-second
  refresh interval were verified through that proxy after container recreation.

## Previous platform verification

Verified on 2026-11-27 using Python 3.12.14, uv 0.12.5, and the locked dependencies.
The current deployment is local Docker PostgreSQL, Kafka, Connect, initializer,
FastAPI, and the feature worker. No hosted database or identity service is used.

## Local deployment

- `docker compose up -d --build --wait` built the application image, created fresh
  application-owned volumes, completed initialization, and started healthy local
  services. The generated `.env` uses local host/container URLs and a local database
  password. Its API token was preserved, permissions are 0600, and Git ignores it.
- PostgreSQL 16.6 reports `wal_level=logical`, ten available replication slots, and
  replication permission. The main connector uses `postgres:5432/technocraft`
  directly over the Compose network; the host uses `127.0.0.1:55432`.
- The official training CSVs were imported once into the fresh local database:
  **24,582 source transactions**, **1,890 source labels**, and **35 merchants**.
  No remote records or remote schema settings were changed during this migration.
- Debezium's initial snapshot and the worker accounted for **24,429 canonical
  transactions**, **153 duplicates**, and **1,890 ingested labels**, with zero pending
  publications. Connector/task state is RUNNING and consumer lag is zero.
- The immutable artifact has 28 features and checksum
  `8b0fb678f4ac4f1215ff8cff040cc85016254340730b849d82e5cd091f8960dd`.
- Real HTTP requests returned 200 for summary, trends, breakdowns, merchant and
  transaction lists, filter options, data status, transaction detail, and feature
  retrieval. Missing credentials returned 401. Product responses excluded card
  identifiers. Full-period summary, trend, and breakdown amounts agree exactly.
- A canonical transaction's Feast online values contain all 28 fields and the same
  amount as its API transaction record. The online, offline, and registry stores
  all use the local PostgreSQL database.
- Supabase settings, keys, and remote URLs were removed from `.env`, Compose, and
  application authentication. API authentication uses the existing private local
  token without network calls. The prior hosted-auth-only crypto dependency was
  removed; any remaining JWT library is a transitive Feast dependency.

## Regression tests

- **46 unit/PostgreSQL integration tests passed**; the separate E2E test is opt-in.
  The only warning is an upstream Starlette TestClient/httpx deprecation notice.
- Tests cover categorical encoding, amount policies, immutable artifacts,
  deduplication and replay effects, publication-failure recovery, Feast historical/
  online parity, SQLModel metrics/filters/pagination, local authentication, privacy,
  inactive merchants/days, timezone boundaries, input validation, and data freshness.
- Initialization was exercised twice in a disposable `technocraft_test` database;
  source counts and artifact checksum were unchanged on the second run.
- Legacy card-free imports still work: setup adds the missing generated date
  without restoring card identifiers, and all official rows preserve the same
  fitted artifact. Compatibility tests use only disposable local databases.
- The default database integration suite rejects names outside `technocraft_test*`.
  E2E verification rejects non-local databases and names outside `technocraft_e2e*`,
  and assigns a separate Kafka/connector/slot namespace derived from its database.

## End-to-end and restart checks

- The separate E2E test passed in 111.23 seconds using its own disposable database,
  connector, replication slot/publication, topics, and consumer groups. It shared
  infrastructure with the running main stack without appending fixtures to the
  main source tables.
- The snapshot accounted for 24,583 records including one concurrent arrival,
  producing 24,430 canonical rows and all 1,890 labels in the test database.
- Five commit-to-Feast timings were **1.015, 1.215, 1.013, 1.013, and 1.012 seconds**,
  all below the five-second target.
- A hard-killed worker resumed, processed the downtime arrival, and a fresh Kafka
  group replayed retained events without increasing canonical feature counts.
- A second `docker compose up -d --wait` reapplied the final environment and
  completed initialization using the existing source records and frozen artifact.
  The main database retained its original source counts and published features.

## Persistent storage and limits

The main deployment owns `technocraft_postgres-data` and `technocraft_kafka-data`.
Existing unrelated databases, older test volumes, and the prior hosted project
were preserved. Verification arrival fixtures are confined to a separate E2E
PostgreSQL database and never appended to the main source or CSV files.

This is a single-broker local deployment with loopback-only published ports.
Anomaly interfaces serve the integrated AI engine's stored results (32 episodes,
82 flagged merchant-days, 50 flagged test days in `backend/outputs/y_pred_anomalies.csv`).
Engine metrics and benchmarks are recorded in [models/TEST_METRICS.md](models/TEST_METRICS.md)
and the notebooks. Beyond Detection extensions ship inside `technocraft_backend.ml`
but are not exposed by this API.
