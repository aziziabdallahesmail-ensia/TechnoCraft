# Feature audit: web console

Audit of the platform as it runs on 27 Nov 2026 (`docker compose up`, console at http://127.0.0.1:8080).
Each line has **what it does**, **how to check it**, **where the data comes from**, and a **status**:

- ✅ works (checked live)
- ⚠️ works with a limitation
- ❌ missing or not connected

Where the data comes from:

- **LIVE DB**: computed by the backend from PostgreSQL each time the screen loads.
- **ENGINE FILES**: read from the AI engine's result files (`backend/artifacts/`, `backend/outputs/`). These are produced offline and only change when someone re-runs the engine.
- **PROFILING DB**: written by the profiling worker every 5 minutes.

---

## 0. Global (every screen)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 0.1 | Sign-in with access token | Open the site in a private window → you land on Sign-in. A wrong token shows "not accepted"; the right one (`API_TOKEN` in `.env`) opens the overview. | `GET /auth/me` | ✅ |
| 0.2 | Protected screens | Sign out, then type `/merchants` in the address bar → you are sent to Sign-in. | — | ✅ |
| 0.3 | "Keep me signed in" | Tick it and close the browser → you are still signed in. Untick it → you are signed out when the tab closes. | browser storage | ✅ |
| 0.4 | Data freshness badge (Live / Catching up / Stale / No data) | Hover the badge for latest transaction, last processed, worker heartbeat. Stop the worker (`docker compose stop worker`) → the badge turns "Stale" within about 30 s. | `GET /data/status` | ✅ |
| 0.5 | Refresh button + auto-refresh (off / 30 s / 1 min / 5 min) | Click Refresh → a "Data refreshed" message appears. The timer menu changes the interval. | — | ✅ |
| 0.6 | Theme toggle (dark/light, or key `d`) | Click sun/moon. | — | ✅ |
| 0.7 | Global filters: period, merchant, category, channel, status, data split | Change any filter → every card updates. Filters stay in the URL, so they survive page changes, reloads and shared links. "Reset" clears them. | `GET /filters` | ✅ |
| 0.8 | Error / empty / unavailable / stale states | Stop the backend (`docker compose stop backend`) → screens show "Monitoring service unreachable" with Retry. Pick a period with no data → "No activity". | — | ✅ |
| 0.9 | Responsive and accessible | Narrow the window: the sidebar collapses and cards stack. Tab key navigates rows and buttons. | — | ✅ |

## 1. Network overview (`/`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 1.1 | Anomaly banner (top 3 most critical) | Visible at the top. Click a merchant → anomaly detail. | ENGINE FILES | ✅ |
| 1.2 | Transaction activity card: total, change vs previous period, 14 daily bars, busiest day, active merchants, "Explore transactions" | Hover a bar → count for that day. | LIVE DB | ✅ |
| 1.3 | Value processed: total amount, average, previous period, accepted share | Hover the big number → exact amount. | LIVE DB | ✅ |
| 1.4 | Rejection watch: overall % declined + % declined per payment channel | Click a channel → the whole site filters to it. | LIVE DB | ✅ |
| 1.5 | Activity over time: count / value / average / rejected / rejection rate, daily or hourly | Hourly only works for periods ≤ 31 days. | LIVE DB | ✅ |
| 1.6 | Transaction outcomes: accepted / declined / refunded / cancelled | — | LIVE DB | ✅ |
| 1.7 | Where activity comes from: by category or channel; count / value / rejection rate | Click a bar → filters the site. | LIVE DB | ✅ |
| 1.8 | Merchant watchlist: highest rejection rates (≥ 10 transactions) | Click a merchant → merchant detail. | LIVE DB | ✅ |
| 1.9 | Test period (25 Oct–13 Nov) on the dashboard | Set the period to November → empty. | LIVE DB | ⚠️ the test CSV is **not imported** into the database, so the dashboard only covers 1 Sep–24 Oct |

## 2. Anomalies (`/anomalies`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 2.1 | List of 32 anomaly episodes: merchant, dates, type, score (0–1), criticality | 10 critical, 8 high, 14 medium. 25 of them are in the test period. | ENGINE FILES | ✅ |
| 2.2 | Filter by type and criticality, plus global filters | Choose "Rejection rate spike". | ENGINE FILES | ✅ (channel/status filters are ignored, because an anomaly concerns a merchant-day, not a channel) |
| 2.3 | Sorted most critical first, click → detail | — | — | ✅ |

## 3. Anomaly detail / explanation (`/anomalies/EP-xxxx`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 3.1 | Plain-language explanation | e.g. EP-0016: "58% of payments rejected instead of about 3%…" | ENGINE FILES (rendered by `ml/pipeline/explain.py`) | ✅ |
| 3.2 | Observed vs usual level (bars + % difference) | EP-0016: 0.58 vs 0.034. | ENGINE FILES | ✅ |
| 3.3 | Contributing factors with weights | EP-0016: rejections 71%, deep models 19%, unusual combination 10%. | ENGINE FILES | ✅ |
| 3.4 | Chart around the event (anomalous days in red) | Works for train-period episodes (e.g. EP-0016). | LIVE DB | ⚠️ empty for the 25 test-period episodes (test data not in the database) |
| 3.5 | "Supporting transactions" button | Same as above. | LIVE DB | ⚠️ empty for test-period episodes |
| 3.6 | Recommended action + responsible team | The API returns it (e.g. "Gateway & Authorization Ops — check authorisation responses…"). | ENGINE FILES | ❌ **not displayed** |
| 3.7 | Estimated money impact (DZD) | Returned by the API. | ENGINE FILES | ❌ not displayed |
| 3.8 | Network-wide incident ("same pattern hit 25 merchants at once") | The text mentions it; the incident id is returned. | ENGINE FILES | ⚠️ text only, no link or page |
| 3.9 | French explanation | Returned by the API (`explanation_fr`). | ENGINE FILES | ❌ not displayed |

## 4. Merchants (`/merchants`) and merchant detail (`/merchants/MER-xxxx`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 4.1 | Searchable, sortable, paginated table; inactive badge; CSV export | Type "52" in search; click column headers. | LIVE DB | ✅ |
| 4.2 | Merchant KPIs vs previous period | — | LIVE DB | ✅ |
| 4.3 | Merchant curve, channels, outcomes, latest 10 transactions | Click a transaction → detail panel. | LIVE DB | ✅ |
| 4.4 | Merchant anomaly banner | Open MER-5940. | ENGINE FILES | ✅ |
| 4.5 | Merchant profile card (rhythm, group membership) | Bottom of the merchant page. | PROFILING DB | ✅ |

## 5. Transactions (`/transactions`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 5.1 | Filtered, sortable, paginated table; CSV export | — | LIVE DB | ✅ |
| 5.2 | Quality column (flags) | 743 of 24,429 transactions have a flag. Hover a flag to see which. | LIVE DB | ✅ |
| 5.3 | Detail panel: processing state, duplicate resolution, quality flags, 28 model features | Click a row, or type an ID in "Find by source ID". | LIVE DB + Feast | ✅ |
| 5.4 | Card numbers never shown | Look at any table or panel. | — | ✅ |

## 6. Merchant profiling (`/profiling`, `/profiling/clusters/:id`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 6.1 | Groups of merchants with similar daily rhythm (DTW + k-means), recomputed every 5 min | 3 groups currently. | PROFILING DB | ✅ |
| 6.2 | Group page: typical pattern, channels, categories, members | Click a group. | PROFILING DB | ✅ |

## 7. Pipeline status (`/system`)

| # | Feature | How to check | Data | Status |
|---|---|---|---|---|
| 7.1 | Import progress, clean/duplicate/quarantined counts, Kafka lag, worker heartbeat, feature schema | Expected: 24,582 source rows, 24,429 clean, 153 duplicates, 0 quarantined. | LIVE DB | ✅ |

## 8. Built in the backend but not in the console

| Feature (spec reference) | Where the code is | Status |
|---|---|---|
| Model card: selected model, held-out F1 0.97, prediction-file SHA-256 | `GET /model` | ❌ no screen |
| E1 7-day forecast | `ml/extensions/forecast.py` | ❌ only in the separate standalone API `ml/main.py` |
| E2 "Ask the dashboard" assistant | `ml/extensions/assistant.py` | ❌ same |
| E3 triage / priority queue | `ml/extensions/triage.py` | ❌ same |
| E4 merchant brief for banks | `ml/extensions/brief.py` | ❌ same |
| Advanced explainability (exact Shapley values, SHAP, "normal range", decision trace) | `ml/pipeline/xai.py` | ❌ same |
