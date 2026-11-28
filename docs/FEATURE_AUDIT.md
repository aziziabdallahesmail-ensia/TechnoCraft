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
| Data management | Load, clean, filter by merchant, period, category, channel | ✅ | Cleaning pipeline (duplicates, missing and negative amounts, unknown categories) runs through CDC into PostgreSQL. The training CSV is loaded in the database; the test CSV is used, **by design**, by the engine (overview, anomalies, predictions) and by the streaming simulation, so the Transactions and Merchants pages cover 1 Sep–24 Oct. |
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
| E2 Dashboard assistant (FR/EN/Darija, grounded, refusals, data residency) | ✅ | Available (en, fr, dz); refuses accusatory questions; read-only views only. The prototype uses a hosted model and is disabled by default; **the product targets a local open-source LLM hosted at SATIM** (stated in D4, D5 and `docs/assistant.md`), so no data leaves SATIM. |
| E3 Triage and priority queue | ✅ | `GET /triage`: incidents merged by root cause, strict ranking with documented weights, owner, first steps, replayable with `as_of`. Data from the offline run. |
| E4 Root cause and bank briefs | ✅ | `/network/incidents` (5 Nov e-commerce incident, 25 merchants), `/anomalies/{id}/root-cause`, `/merchants/{id}/brief`. Data from the offline run. |
| Value case page | ✅ | `/ops/value-case` and the **Value case** screen (B3 calculator). |
| PDF report export | ✅ | `GET /reports/dashboard.pdf` → 200 in 0.3 s; multi-value filters. |
| Critical email alerts | ✅ | Admins, Mailpit or SMTP, critical-only, once per episode, one email per admin. Email links checked working. Gmail delivery may need *Not spam* once (see `docs/alerts.md`). |
| Merchant profiling | ✅ | `/profiling/clusters` answers in 0.2–0.8 s (5.3 s only on the first request after a restart). |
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
| D4 | Architecture, module interactions, stack, timestamped decision log | ✅ | `docs/architecture.md`, `docs/models/ARCHITECTURE.md`, `docs/technical/stack-and-decision-log.{tex,pdf}` (committed). |
| D5 | Business pack B1–B4 + justification of extensions | ✅ | `docs/business/` B1–B4 with traceability, and **B5 extensions justification** (`B5-extensions-justification.pdf`). |
| D6 | Final demonstration | ✅ | Pitch deck `docs/presentation/index.html` (14 slides, notes). Demo path: overview → triage → critical anomaly → value case. |

## 6. Quality checks

| Check | Result |
|---|---|
| Backend tests (`pytest -m 'not e2e'`, real PostgreSQL) | ✅ 255 passed, 5 skipped, 0 failed (1 min 43 s) |
| Frontend type check and lint | ✅ no errors |
| Lint `ruff` | ✅ except 4 long lines in `insights.py` (pre-existing) |

---

## Remaining items (accepted limits)

All blocking items from the first audit are fixed: deliverables committed, D5 extension justification written, alert links working, overview filters and resizable assistant restored, README updated, Debian-download retry restored.

Accepted limits, to state honestly in the demo:

1. **Offline engine results**: triage, forecast, network incidents, merchant briefs and the overview read the engine's exported results (`backend/artifacts/`); they refresh when the engine is re-run, not continuously. Live detection and the streaming simulation show real-time processing.
2. **Assistant model**: hosted in the prototype, local open-source LLM at SATIM in production.
3. **Streaming simulation**: launcher fixed for `docker-compose`; run it once (`--days 2`) before the demo to confirm timing on the demo machine.
