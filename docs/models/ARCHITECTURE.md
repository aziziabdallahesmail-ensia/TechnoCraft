# Technical documentation (D4)

## 1. System architecture

```
 data/X_train, X_test, y_train, template (CSV)
        │
        ▼
┌───────────────────────────── backend (Python, FastAPI) ─────────────────────────────┐
│ pipeline/cleaning.py   dedup · invalid rows · sign errors · imputation · PAN → token │
│ pipeline/features.py   merchant-day grid (onboarding → last day), counts, value,     │
│                        statuses, hourly profile, channel mix                          │
│ pipeline/detector.py   online robust baseline + per-signal evidence (−log10 p)        │
│                        single-day and 2–4-day windows                                 │
│ pipeline/systemic.py   network layer: channel/category incidents + hour-window scan   │
│ pipeline/model.py      Isolation Forest support · fusion → score · hysteresis →       │
│                        episodes · type · criticality                                  │
│ pipeline/explain.py    facts → EN/FR text · independent verification                  │
│ pipeline/run.py        orchestration → outputs/y_pred_anomalies.csv + artifacts/      │
│ pipeline/evaluation.py validation · alternatives · ablations → MODEL_REPORT.md        │
│ extensions/forecast.py E1 LightGBM quantile + conformal + backtest                    │
│ extensions/assistant.py E2 on-prem semantic parser → read-only tools                  │
│ extensions/triage.py   E3 incident grouping · strict priority · as-of replay          │
│ extensions/brief.py    E4 grounded merchant brief for acquiring banks                 │
│ store.py               analytical queries (KPIs, series, breakdowns, heatmaps…)       │
│ main.py                REST API (/api/*) + serves the built SPA                       │
│ SQLite (artifacts/operator_actions.sqlite)  operator actions only — raw data immutable │
└──────────────────────────────────────────────────────────────────────────────────────┘
        │  JSON over HTTP (same origin)
        ▼
┌──────────── frontend (React 18 + TypeScript + Vite + Tailwind + Recharts) ────────────┐
│ Overview · Triage · Anomalies · Explanation · Merchants · Transactions · Root cause · │
│ Look ahead · Model lab · Bank brief (print) · Assistant drawer                        │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

**Runtime flow.** At startup `Store()` calls `run_pipeline()`, about 8 s on a laptop. This recomputes every metric from the CSVs and writes the submission. The API then answers from memory in under 50 ms per call. `POST /api/pipeline/rerun` recomputes on demand.

## 2. Module interactions

| Producer | Consumer | Contract |
|---|---|---|
| cleaning | features, store | cleaned transactions (no PAN; `card_token`, `amount_valid`, `amount_sign_fixed`) |
| features | detector | one row per merchant-day, explicit zero rows for silent days |
| detector | systemic, model | expected values + evidence columns `e_*`, `w_*` |
| systemic | model, triage, explain, rootcause | incidents list + member table (merchant, date, evidence) |
| model | explain, triage, forecast, store | `anomaly_score`, `is_anomaly`, `episode_id`, `signal`, `criticality`, `health` |
| explain | store/API, triage, brief, assistant | `facts` dict (numbers) + rendered text; `verify_facts` |
| forecast | store/API, brief, assistant | P10/P50/P90 per merchant-day, network band, backtest metrics |

## 3. Stack and justification

| Choice | Why | Alternative considered |
|---|---|---|
| **Python + pandas/scipy/scikit-learn/LightGBM** | The statistical tests (NB, beta-binomial), Isolation Forest and quantile GBMs are all native; one language from data to API. | R or Spark: unnecessary at 33k rows. |
| **FastAPI** | Typed REST, automatic OpenAPI docs at `/docs`, serves the SPA, so there is one process to boot for the audit. | Django: heavier. Flask: no typing or docs. |
| **In-memory store + CSV/JSON artifacts** | 2.6k merchant-days fit in memory, every number is recomputed at boot (reproducibility), and there is no DB server to install. | PostgreSQL / DuckDB: worth it at production scale; the `Store` interface isolates the swap. |
| **SQLite for operator actions** | Durable, zero-install, and kept separate from raw data ("reflect recovery without mutating raw data"). | Writing back into data: forbidden by design. |
| **React + TypeScript + Vite + Tailwind + Recharts** | Fast to build an interactive, accessible dashboard; type-safe; one static bundle served by the backend. | Streamlit / Dash: quicker but limited UX and navigation. |
| **No external LLM** for the assistant | Algerian data-residency and banking-secrecy constraints; deterministic and testable; zero hallucination of numbers. | Cloud LLM API: rejected (data leaves the premises). An on-prem LLM could later be added for phrasing only. |

Tested versions: Python 3.11.5, pandas 2.2.2, numpy 2.0.0, scipy 1.17.1, scikit-learn 1.8.0, LightGBM 4.7.0, FastAPI 0.165.0, uvicorn 0.54.0; Node 20.19, React 18.3.1, Vite 5.4.8.

## 4. Key algorithms

### 4.1 Baseline ("what is normal")
- `level` = median over the merchant's last ≤ 28 **normal** days of `count / weekday_factor`.
- **Contamination gate:** a day whose evidence is ≥ 4 does not enter future baselines.
- **Weekday factors** are estimated per category on normal training days, shrunk towards the network profile (k = 20). The Algerian weekend (Fri–Sat) is about +11%.
- **Holiday factor:** on a calendar holiday, `median(obs / expected)` over other merchants of the same category that day. Shops drop to about 20%, restaurants are unchanged, and the model learns this the same day.
- **Cold start:** the merchant's short history is blended with the category peers' median (3 pseudo-days). The opening threshold is +12 during the first days.
- **Warm-up:** the first days of the dataset use the merchant's first 14 days.

### 4.2 Evidence (−log10 p, capped at 15)

| Signal | Test |
|---|---|
| Drop / interruption / surge | Negative-binomial (α estimated on training normal days) |
| Rejections | Beta-binomial (κ = 80) vs the merchant's smoothed rate; also per channel, Bonferroni-penalised |
| Cancellations / refunds | Beta-binomial |
| Value surge | `min(z_total_value, z_trimmed_ticket)`, so one huge payment cannot trigger it alone |
| Channel mix | G-test (down-weighted ×0.5) |
| Drift | Last-7-day mean vs the 15–56-day-old level; requires the current day to be low too |
| Multi-day | Pooled 2–4-day windows; every day must deviate in the same direction (no bleeding into recovery days) |

### 4.3 Network layer
- For each channel-day, a beta-binomial test with κ = 400.
- If the evidence is ≥ 8, an exact Kulldorff-style likelihood-ratio scan over all hour windows [h1, h2] localises the incident.
- **Members** are merchants with ≥ 2 rejections in the window, or 100% of their window payments rejected.
- A member's evidence is `min(network, own + 2)`.

### 4.4 Decision
- `score = 100·(1 − e^(−E/5))` where `E = max(evidence) + 0.15·max(0, second − 1.3)`.
- Open at 60, extend adjacent same-family days at 42.
- Criticality bands: Critical ≥ 90, High ≥ 78, Medium ≥ 60.
- Type is the strongest evidence; a drop becomes an **interruption** if the day has 0 transactions or ≤ 10% of expected.

### 4.5 Forecast (E1)
- A global LightGBM quantile model (0.1/0.5/0.9) is trained on `log1p(y) − log1p(level)` for direct horizons 1–7.
- Features: weekday, weekend, holiday, same-weekday lag, 7-day mean, 28-day median, trend, zero days, age, category, 7-day rejection rate.
- Training uses normal days only.
- Rolling-origin backtest (4 origins). Split-conformal widening brings 80% coverage from 0.71 to 0.80.
- Error: WAPE 0.25 vs 0.33 for same-weekday-last-week.

### 4.6 Triage (E3)
- `priority = 35·impact + 25·urgency + 20·confidence + 10·breadth + 10·actionability`.
  - impact: log-scaled DZD
  - urgency: ongoing / recovering / resolved × duration
  - confidence: 1 − 10^(−E/2)
- Systemic merchant-days are merged into one network incident.
- Strict rank with a deterministic tie-break. `as_of` recomputes the queue from data up to that date.

## 5. Quality and safety guarantees (automated, `backend/tests/`)

| Test | Guarantee |
|---|---|
| `test_submission_matches_template` | 711 rows, same keys and order, binary flag, continuous score |
| `test_pipeline_is_deterministic` | two independent runs produce the same SHA-256 |
| `test_every_explanation_is_grounded` | every number in every explanation is recomputed from raw records |
| `test_no_forbidden_wording_in_outputs/source` | prohibited wording appears nowhere (EN/FR/AR) |
| `test_card_numbers_never_exposed` | no masked PAN pattern in any API payload |
| `test_assistant_refusals` | out-of-scope, card-data and prohibited-wording questions are refused |
| `test_public_holiday_handled` | holiday measured and not flagged |
| `test_new_merchant_cold_start` | onboarded merchants use the cold-start baseline |
| `test_api_smoke` | every endpoint answers; explanations verify |
