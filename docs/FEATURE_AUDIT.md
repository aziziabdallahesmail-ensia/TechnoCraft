# Feature and requirements audit

Audit of the whole platform against the official **Participant Specification** (sections 2–9 and
deliverables D1–D6), run on **28 Nov 2026** on branch `feature/alia-tliba` at `23a486d` (same code as
`main` after PR #12), with the Docker stack running (`http://127.0.0.1:8080`).

Status:

- ✅ **Works**: checked live (API call, test, or file check).
- ⚠️ **Works with a limitation**: usable, but with a gap the jury or IT team may notice.
- ❌ **Missing or broken**: not done, or fails when checked.

Each line says how it was checked. Fix priorities are at the end.

---

## 1. Platform capabilities (spec §3)

| Capability | What SATIM expects | Status | Evidence / limitation |
|---|---|---|---|
| Data management | Load, clean, filter by merchant, period, category, channel | ⚠️ | Cleaning pipeline (duplicates, missing and negative amounts, unknown categories) runs through CDC into PostgreSQL. **Only the training CSV is in the database**: `X_test_transactions.csv` (25 Oct–13 Nov) is not loaded, so the Transactions and Merchants pages and the database-backed figures stop at 24 Oct. The test period is visible only through the engine's results. |
| Activity monitoring | Dashboard with activity, value, rejections, trends, breakdown by merchant and channel, anomalies | ✅ | Network overview (verdict, 4 KPIs, needs attention, expected-activity chart) for the test period, with all six filters. *Fixed after this audit:* the filters reverted by `963fd1a` were restored (merchant and split filter the engine scores; channel and status narrow to matching merchants, with a note). |
| Anomaly detection | AI engine in the backend, criticality level and continuous score | ✅ | `GET /anomalies`: 32 episodes (10 critical, 8 high, 14 medium) with a score from 0 to 1. Live detection worker runs in the `detection` container; current mode `artifacts` serves the engine's stored run. |
| Explanation | Merchant, period, indicator, observed against reference, factors, plain-language text | ✅ | `GET /anomalies/EP-0016/explanation`: "58% of payments rejected instead of about 3%", reference = last 28 normal days, factors with weights, owner and action. Exact Shapley decomposition on `/xai`. |
| Navigation | Overview → merchant → transactions → anomalies → explanation | ✅ | All routes load; drill-down links keep their filters. |
| Signals S1–S5 | Drop, surge, rejection rise, interruption, atypical | ✅ | All five official types present in the results (DROP_VOLUME, SPIKE_AMOUNT, SPIKE_DECLINED, INTERRUPTION, ATYPICAL_SURGE), plus cancellations, refunds, channel shift and gradual decline. |

## 2. Rules (spec §3.2, §3.3, §4)

| Rule | Status | Evidence |
|---|---|---|
| Never worded as fraud | ✅ | No forbidden term in `frontend/src` or in anomaly results. Tests `test_no_forbidden_wording_*` enforce it. The assistant refuses such a question with a neutral answer (checked live). |
| Everything computed by the backend | ⚠️ | Live figures come from PostgreSQL; detection runs in the `detection` container. **Triage, network incidents, forecast, merchant brief, XAI and the overview read files exported by an offline engine run** (`backend/artifacts/`). They are computed by backend code, not pasted into the frontend, but they don't refresh while the stack runs. The jury may question this; see `docs/LIVE_DETECTION.md`. |
| No card numbers exposed | ✅ | Scanned 7 endpoints (transactions, anomalies, overview, triage, network, summary): no `masked_pan` and no card pattern. The test `test_card_numbers_never_exposed` enforces it. |
| Official data only; holidays cited | ✅ | Only the official CSVs are used; the Algerian holiday calendar is cited in `ml/config.py`. |

## 3. Beyond detection: extensions (spec §3.4)

| Extension | Status | Evidence / limitation |
|---|---|---|
| E1 Forecast (7 days, intervals, backtest) | ⚠️ | `GET /forecast?target=n_tx` and `amt_acc`: P10/P50/P90, backtest and TreeSHAP drivers. Computed by the offline engine run, so not refreshed live. |
| E2 Dashboard assistant (FR/EN/Darija, grounded, refusals, data residency) | ⚠️ | Available (`/assistant/status`: en, fr, dz). Refuses accusatory questions. **It sends questions and approved query results to Google Gemini**, which conflicts with the spec's Algerian data-residency and banking-secrecy constraint. It also asked "which year?" for "October" instead of using the data's year. |
| E3 Triage and priority queue | ✅ | `GET /triage`: incidents merged by root cause, strict ranking with documented weights, owner, first steps, replayable with `as_of`. Data from the offline run. |
| E4 Root cause and bank briefs | ✅ | `/network/incidents` (5 Nov e-commerce incident, 25 merchants), `/anomalies/{id}/root-cause`, `/merchants/{id}/brief`. Data from the offline run. |
| Value case page | ✅ | `/ops/value-case` and the **Value case** screen (B3 calculator). |
| PDF report export | ✅ | `GET /reports/dashboard.pdf` → 200 in 0.3 s; multi-value filters. |
| Critical email alerts | ❌ **bug** | Sending works (4 admins, 20 alerts recorded, Mailpit or SMTP). **The "Review the anomaly" link in every email returns 404**: alerts use the live detector's episode ids (`<run uuid>:EP-0002`), while the console serves the engine's stored episodes (`EP-0016`) in the current `artifacts` mode. Gmail delivery may still land in spam (see `docs/alerts.md`). |
| Merchant profiling | ⚠️ | `/profiling/clusters` works but takes **5.3 s** to answer. |
| Streaming simulation | ⚠️ | Separate stack (`python backend/scripts/simulate_stream.py`). The launcher failed on machines with only `docker-compose`; fixed locally (uncommitted). End-to-end run not verified in this audit. |
| Resizable assistant panel | ✅ | Reverted by `963fd1a`, *restored after this audit* (shared drag handle with the transaction panel). |

## 4. Submission and reproducibility (spec §6.3, §8)

| Item | Status | Evidence |
|---|---|---|
| `y_pred_anomalies.csv` matches the template | ✅ | 711 rows, same `(merchant_id, date)` order as `y_pred_template.csv`, columns `merchant_id, date, is_anomaly, anomaly_score`; 50 flagged; scores 5.0–95.0. |
| Generated by code, never by hand | ✅ | `python -m technocraft_backend.ml.pipeline.run` writes it; `test_pipeline_is_deterministic` checks the SHA-256 is identical on re-run. |
| Model evaluation: precision, recall, F1, FPR, PR ranking on `y_train`; what `y_train` cannot capture | ✅ | `docs/models/MODEL_REPORT.md` and `TEST_METRICS.md` report all of them, including blind spots (holidays, new merchants, drift, systemic outages). |
| At least one rejected alternative | ✅ | LightGBM 0.44, Isolation Forest 0.61, 3σ 0.31 against the engine (`docs/models/DECISION_LOG.md` D-003). |
| README runs the platform without help | ✅ | One command (`docker compose up -d --build --wait`), `docker-compose` noted. *Updated after this audit:* overview, filters, PDF report, alerts and Mailpit, assistant, simulation, configuration, API and a deliverables map (D1–D6). Remaining risk: the detection image can fail on networks that drop Debian mirror connections (troubleshooting entry added). |
| Decision log: 8+ entries with genuine timestamps | ✅ | `docs/decision-log.md` (37 entries) and `docs/models/DECISION_LOG.md` (17), dated by Git commits; consolidated log in D4. |

## 5. Mandatory deliverables (spec §7)

| Slot | Deliverable | Status | Evidence / gap |
|---|---|---|---|
| D1 | Working web platform | ⚠️ | All 24 feature endpoints answer 200; console loads. Limitations listed above (test-period data, overview filters, alert links). |
| D2 | AI engine: code, rejected alternative, validation, metrics, blind spots | ✅ | `backend/src/technocraft_backend/ml/`, notebooks, `docs/models/`. |
| D3 | Source code, pipeline, README, predictions | ⚠️ | Complete except the README gaps above. |
| D4 | Architecture, module interactions, stack, timestamped decision log | ⚠️ | `docs/architecture.md`, `docs/models/ARCHITECTURE.md`, and `docs/technical/stack-and-decision-log.{tex,pdf}`. **`docs/technical/` is not committed.** |
| D5 | Business pack B1–B4 + justification of extensions | ❌ | B1–B4 written with traceability (`docs/business/`), **not committed**. **The business justification of the extensions** (E1–E4, alerts, report, value case), required by D5, **is not written**. |
| D6 | Final demonstration | ⚠️ | Pitch deck in `docs/presentation/index.html` (14 slides, notes), **not committed**. Demo path: overview → triage → critical anomaly → value case. |

## 6. Quality checks

| Check | Result |
|---|---|
| Backend tests (`pytest -m 'not e2e'`, real PostgreSQL) | ✅ 255 passed, 5 skipped, 0 failed (1 min 43 s) |
| Frontend type check and lint | ✅ no errors |
| Lint `ruff` | ✅ except 4 long lines in `insights.py` (pre-existing) |

---

## What to fix, in priority order

1. **Commit the deliverables**: `docs/technical/`, `docs/business/`, `docs/presentation/`, and the simulation launcher fix. Without this, D4, D5 and D6 material is missing from the submission.
2. **Write the D5 extension justification** (1–2 pages): why each extension (forecast, assistant, triage, root cause, alerts, PDF report, value case) matters to SATIM and what it changed.
3. **Fix the alert email links** in `artifacts` mode (link to the matching engine episode, or switch `DETECTION_RESULTS_SOURCE=database` so the console and alerts share the same episodes).
4. ~~Restore the overview filters and the resizable assistant panel~~ (done).
5. **Load `X_test_transactions.csv` into the database** (as the simulation does, `source_split='test'`), so the Transactions and Merchants pages cover 25 Oct–13 Nov like the overview.
6. ~~Update the README~~ (done).
7. **Address the assistant's data residency**: state it as a known limit in the demo, or switch to a local model or the deterministic parser for SATIM deployment.
8. Restore the Debian-download retry in the detection image, and speed up `/profiling/clusters` (5.3 s).
