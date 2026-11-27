# SATIM Pulse — Payment Anomaly Intelligence

An integrated full-stack platform that monitors merchants' payment activity, detects **operational anomalies** with an AI engine running inside the backend, explains each one in plain language (EN/FR), and helps SATIM operators decide **what to handle first**.

*TechnoCraft 2026 · ENSIA × SATIM*

---

## 1. Run it (reproducibility audit)

**Requirements:** Python 3.10+ and Node.js 18+ (tested: Python 3.11.5, Node 20.19).

```bash
./run.sh                    # first run: installs deps, builds the UI, runs the pipeline, serves everything
# open http://127.0.0.1:8000
```

`PORT=8010 ./run.sh` uses another port. Equivalent manual steps:

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
cd backend
../.venv/bin/python -m app.pipeline.run          # -> outputs/y_pred_anomalies.csv (+ artifacts/)
../.venv/bin/python -m app.pipeline.evaluation   # -> artifacts/evaluation.json + docs/MODEL_REPORT.md
../.venv/bin/python -m pytest -q                 # automated guarantees (18 tests, ~8 min)
../.venv/bin/uvicorn app.main:app --port 8000    # API + UI
```

On startup the backend **recomputes everything from `data/X_*.csv`** (about 3 min, mostly training the deep models): cleaning, features, detection, explanations, forecasts and `outputs/y_pred_anomalies.csv`. Nothing is hard-coded or edited by hand, and the run is deterministic (fixed seeds). The SHA-256 of the submission is shown in *Model lab* and checked by `test_pipeline_is_deterministic`.

| Deliverable | Where |
|---|---|
| D1 Web platform | `frontend/` (React + TS) served by `backend/app/main.py` |
| D2 AI engine + validation | `backend/app/pipeline/` · `docs/MODEL_REPORT.md` · *Model lab* screen |
| D3 Predictions | `outputs/y_pred_anomalies.csv` (711 rows, same order as the template) |
| D4 Technical docs | `docs/ARCHITECTURE.md` · `docs/DECISION_LOG.md` |
| D5 Business pack | `docs/business/` (B1–B4) — next phase |

## 2. What the platform does

| Screen | Purpose |
|---|---|
| **Overview** | The 10-second view: open incidents and where to start, KPIs with deltas, network activity vs expected, merchant × day anomaly map, rejection rate by channel. |
| **Triage queue (E3)** | Related anomalies merged into incidents, **strictly ranked** by impact, urgency, confidence, breadth and actionability, with owner, first steps, ack/assign/notes (stored separately, raw data untouched) and an **as-of replay** slider. |
| **Anomalies → Explanation** | Every flagged merchant-day shows: the indicator, observed vs historical reference, contributing factors, hour-by-hour view, peer/incident context, estimated impact, recommended action, EN/FR text, and **proof of grounding** (each number recomputed from the raw records). |
| **Merchants** | Health score, sparkline vs expected, merchant detail with ±2σ band, channel mix, hour × day heatmap, 7-day forecast, **printable bank brief (E4)**. |
| **Transactions** | Cleaned records with filters. Card numbers never leave the server; only a salted pseudonymous card reference is shown. |
| **Root cause (E4)** | Network incidents (channel × hour scan), channel × day rejection map, category × day activity map that separates holidays from outages. |
| **Look ahead (E1)** | 7-day quantile forecasts per merchant and network-wide, conformal intervals, rolling backtest vs a naive baseline, look-ahead alerts. |
| **Ask the dashboard (E2)** | A read-only analyst in **English, French and Algerian Darija**, grounded in computed metrics with evidence and deep links. It runs entirely on-premise (no external LLM) and honestly refuses out-of-scope, card-data or prohibited-wording questions. |
| **Model lab** | Pipeline, validation metrics, PR curve, rejected alternatives, ablations, cleaning report, submission hash. |

## 3. The AI engine in one paragraph

The unit of analysis is the **merchant-day**. For every merchant-day the engine computes an *expected* value for each indicator. It uses the merchant's own last 28 normal days, adjusted for day of week (by category) and for public holidays. The holiday effect is measured on peer merchants the same day, using a cited Algerian calendar. Days already judged anomalous are excluded from future baselines, and new merchants borrow their category's level until they have history.

Each deviation becomes statistical evidence (−log10 p) under an explicit model:

| Indicator | Model |
|---|---|
| Activity | Negative-binomial |
| Rejection, cancellation and refund rates (overall and per channel) | Beta-binomial |
| Value and ticket size | Log-normal |
| Channel mix | G-test |
| Long-term level | Drift test |

Evidence is computed for single days and for 2–4-day windows. A **network layer** finds incidents shared by many merchants: a beta-binomial test per channel-day plus an exact scan for the hour window. An **Isolation Forest** adds atypical-profile evidence. The fused evidence becomes a 0–100 score, and **hysteresis** turns scores into episodes: open at the threshold learned from `y_train` (currently 55), extend adjacent days at 42, then refine each episode's onset and bridge one-day gaps.

A **deep-ensemble consensus** adds corroborating evidence on top: five one-class detectors from five paradigms (denoising AutoEncoder, Variational AutoEncoder, Transformer sequence AutoEncoder, k-NN distance, robust Mahalanobis/MCD), fitted on normal training days. Each score becomes a conformal p-value, and the *median* across detectors adds `k · max(0, consensus − 2)` to the evidence. The decision is a **union** of two paths: the engine's own threshold, or a stricter hybrid threshold. The consensus can therefore only *add* detections. It is off on public holidays, which are outside its training data, and an extension it enables must deviate in the episode's direction. The weight `k` and both thresholds are learned from `y_train` (currently k = 3, engine threshold 55, hybrid threshold 70).

**Held-out TEST** (labels of test merchants hidden, 5-fold out-of-fold): **F1 0.968, precision 0.968, recall 0.968, PR-AUC 0.927, episode precision 1.00, episode recall 1.00**. TRAIN: F1 0.984. Without the deep consensus the engine scores TEST F1 0.951. The best standalone neural network (AutoEncoder) scores 0.82, and supervised XGBoost/LightGBM score about 0.61 (TRAIN 0.985: they memorise the 7 labelled episodes). Details are in `docs/TEST_METRICS.md`, `docs/MODEL_REPORT.md` and the notebooks below.

## 3b. Model benchmarks (notebooks)

| Notebook | What it does |
|---|---|
| [`notebooks/01_anomaly_detection_benchmark.ipynb`](notebooks/01_anomaly_detection_benchmark.ipynb) | 24 detectors (statistical, classical, AutoEncoder, VAE, Deep SVDD, RealNVP flow, LSTM/Transformer AE, DevNet, Deep SAD, XGBoost, LightGBM, …) plus the hybrid. TRAIN vs TEST under 5-fold merchant CV with hidden labels, robustness checks and error analysis. Selects the production model. |
| [`notebooks/02_forecasting_benchmark.ipynb`](notebooks/02_forecasting_benchmark.ipynb) | 24 forecasters (baselines, ETS, Theta, SARIMA, Ridge, RF, XGBoost, LightGBM ×4, N-BEATS, LSTM, GRU, TCN, Transformer, DeepAR) on transactions and value. TRAIN-period vs TEST-period rolling backtest, Poisson noise floor and ensembles. Selected: **Transformer**, test WAPE 0.245 (transactions, was 0.259) and 0.305 (value, was 0.320). |

Both notebooks write their winners to `artifacts/model_selection.json`, which the backend reads at start-up, so the selected models are the ones served. Re-run both with `make notebooks` (about 25 minutes). Start-up now takes about 3 minutes because the deep models are trained from scratch, deterministically.

## 4. Rules respected

- **Operational anomalies only.** The prohibited wording never appears in the UI, model outputs, the assistant or the source. This is enforced by `test_no_forbidden_wording_*`, and the assistant refuses such questions.
- **Privacy.** `masked_pan` is replaced by a salted hash at load time and dropped (`test_card_numbers_never_exposed`).
- **Official data only**; the external reference data is the Algerian public-holiday calendar (cited in `backend/app/config.py`).
- **Integrated.** Every metric, detection, explanation, forecast and assistant answer is computed by the backend at runtime.

## 5. Repository layout

```
backend/app/pipeline/   cleaning · features · detector (evidence) · systemic · model (fusion/decision) · explain · run · evaluation
backend/app/extensions/ forecast (E1) · assistant (E2) · triage (E3) · brief (E4)
backend/app/store.py    analytical queries behind the API      backend/app/main.py  FastAPI app
backend/tests/          automated guarantees
frontend/src/           React UI (pages/, components/)
data/                   official CSVs        outputs/  y_pred_anomalies.csv      artifacts/  scores, incidents, evaluation
docs/                   ARCHITECTURE · DECISION_LOG · MODEL_REPORT
```
