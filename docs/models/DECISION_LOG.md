# Decision Log

Each entry records: options considered → decision → evidence → what would change our mind.
Timestamps come from the git history of this file (`git log -p docs/DECISION_LOG.md`).

---

### D-001 · Unit of analysis: merchant-day
- **Options:** transaction-level, merchant-hour, merchant-day.
- **Decision:** merchant-day for detection; hourly profiles are kept for explanations (outage windows, rejection hours).
- **Evidence:** labels and the submission are per merchant-day. Merchants average ~13 transactions/day, so merchant-hour cells hold 0–2 events: too sparse to test reliably.
- **Would change our mind:** merchants with hundreds of transactions/day, or a SATIM requirement for intraday alerting latency.

### D-002 · Cleaning policy
- **Options:** drop all imperfect rows / impute / keep and flag.
- **Decision:**
  - remove 153 + 58 exact duplicates;
  - keep rows with a missing amount for counts and statuses, but exclude them from value metrics;
  - take absolute values for the 35 + 8 negative *Accepted* amounts (sign errors) and flag them;
  - set a missing channel to "Unknown";
  - impute a missing category from the merchant's single category;
  - replace `masked_pan` with a salted token at load time.
- **Evidence:** negative amounts occur on Accepted payments with normal magnitudes; refunds have their own status and positive amounts. Every merchant has exactly one category. Dropping rows with a missing amount or channel would fake small activity drops.
- **Would change our mind:** SATIM confirming negative amounts are reversals (we would then subtract them from value).

### D-003 · Core approach: label-free statistical evidence engine, labels for validation only
- **Options:** supervised classifier (LightGBM) · unsupervised Isolation Forest · rules (3σ) · probabilistic per-signal evidence.
- **Decision:** a probabilistic evidence engine (NB / beta-binomial / log-normal tests vs a robust baseline), with Isolation Forest as a supporting signal.
- **Evidence:** `y_train` has only **7 episodes** (31 days), all between 17 and 24 Oct, and the test contains unseen patterns. Measured on `y_train` (see MODEL_REPORT.md), our engine reaches F1 0.93 vs:

  | Alternative | F1 |
  |---|---|
  | Supervised LightGBM, merchant-grouped OOF | 0.44 |
  | Isolation Forest on raw features | 0.61 |
  | 3σ rule | 0.31 |

- **Would change our mind:** hundreds of labelled episodes covering holidays and network incidents, at which point a supervised layer on top of the evidence features (alternative A4) becomes worthwhile.

### D-004 · Baseline definition ("normal")
- **Options:** whole-period mean · trailing mean · trailing median of normal days.
- **Decision:**
  - median of the last ≤ 28 *normal* days, in weekday-normalised units;
  - days with evidence ≥ 4 are excluded from future baselines (contamination gate);
  - the first days of the dataset use the merchant's first 14 days (warm-up).
- **Evidence:** the median is robust to outliers. Without the gate, a 6-day interruption would drag "normal" down and hide its own continuation. The online design means a day is judged only on the past, as in production.
- **Would change our mind:** strong monthly seasonality (salary days) would require a longer window with day-of-month factors.

### D-005 · Weekday seasonality per category
- **Decision:** multiplicative weekday factors per category, shrunk to the network profile (k = 20).
- **Evidence:** Friday and Saturday (the Algerian weekend) run at about +11% in every category; differences between categories are small but real.

### D-006 · Public holidays: cited calendar + peer-measured effect
- **Options:** ignore · fixed −X% · exclude holiday days · calendar plus an effect measured on the day.
- **Decision:** the official Algerian holiday calendar (external public reference, cited in `config.py`). On a holiday, each merchant's expectation is multiplied by the median ratio observed on its category peers that day (leave-one-out).
- **Evidence:** on 1 Nov 2026, Retail fell to 23% and Electronics to 25% of normal, while Food stayed at 104%. A fixed factor would be wrong for half the categories. Holiday max score: **37.8 with the adjustment vs 55.9 without** (threshold 60); 0 of 35 merchants flagged.
- **Would change our mind:** a holiday where *all* peers of a category are genuinely down because of an outage. Rejection signals stay active on holidays, so a technical outage would still surface.

### D-007 · Multi-day evidence windows
- **Decision:** pool evidence over 2–4-day windows. Every day in the window must deviate in the same direction, and the current day needs at least p < 0.1 on its own.
- **Evidence:** the ablation shows recall 0.65 without windows vs 0.87 with them, with precision unchanged at 1.00. Moderate drops (~45% of normal) are invisible one day at a time. The "same direction" rule removed false flags on recovery days (MER-4705 24 Oct, MER-5940 22 Oct).

### D-008 · Thresholding: hysteresis, open at 60 / extend at 42
- **Options:** single threshold · top-k per day · hysteresis.
- **Decision:** open an episode at score ≥ 60 (evidence ≈ 4.6, p ≈ 2.5e-5); extend to adjacent same-family days at ≥ 42; new merchants need +12.
- **Evidence:** the spec caps the score if test **episode** precision is < 0.40, so isolated weak single-day flags are the main risk. The train sweep gives episode precision 1.00 from 55 to 80 and recall 0.87 at 60. Merchant-grouped CV re-selects thresholds of 47–54 with pooled F1 0.90. We keep 60 for a safety margin on unseen patterns.
- **Would change our mind:** a client answer that a missed outage costs far more than a false alarm (lower to 55).

### D-009 · Network (systemic) incident layer
- **Decision:**
  - detect channel-day rejection incidents at network level, and locate them with an exact hour-window scan;
  - merchants with ≥ 2 rejections in the window are members and receive a prior boost (+2 evidence);
  - triage merges them into **one** incident.
- **Evidence:** on 5 Nov, E-commerce rejections reached 88% between 09:00 and 20:59 vs 2.5% outside that window, across 25 merchants. Per merchant (2–5 payments in the window) the evidence is weak alone; the network view makes it certain.
- **Open question for the Client Desk:** should every impacted merchant-day be flagged individually, or only the incident? (`SYSTEMIC_MEMBER_BOOST` in `model.py` controls it.)

### D-010 · Value surge requires a high *trimmed* ticket
- **Decision:** value evidence = `min(z_total_value, z_ticket_without_largest_payment)`.
- **Evidence:** a single 600 000 DZD payment must not create a "surge". Labelled SPIKE_AMOUNT days show the whole basket shifting (median ticket ×3), which this rule catches (recall 1.00).

### D-011 · Assistant without an external LLM
- **Options:** cloud LLM API · on-prem LLM · deterministic semantic parser over read-only tools.
- **Decision:** a deterministic parser for FR, EN and Darija (Latin and Arabic script), routed to tools over computed metrics, with evidence and deep links. It refuses card-data, prohibited-wording and out-of-scope questions.
- **Evidence:** banking secrecy and Algerian data residency forbid sending data outside the premises. Determinism makes answers testable, and no invented number is possible.
- **Would change our mind:** an on-prem LLM approved by SATIM. We would add it for phrasing only, with numbers still coming from tools.

### D-012 · Forecasting model
- **Options:** seasonal naive · per-merchant ETS · global LightGBM quantile.
- **Decision:** a global LightGBM quantile model (P10/P50/P90), direct horizons 1–7, trained on normal days, with split-conformal calibration.
- **Evidence:** rolling-origin backtest WAPE 0.25 vs 0.33 for the naive baseline; network WAPE 5.8%; 80% interval coverage 0.71 → 0.80 after conformal calibration. Series of 54–74 points are too short for per-series models.

### D-013 · Stack
- **Decision:** Python/FastAPI backend serving a React/TypeScript SPA, an in-memory analytical store recomputed at boot, and SQLite only for operator actions.
- **Evidence:** one process and one command to run (reproducibility audit), and every number is recomputed from the CSVs at startup. See ARCHITECTURE.md §3.

### D-014 · Privacy by construction
- **Decision:** `masked_pan` is hashed with a salt and dropped inside `cleaning.py`, so no later module or endpoint can access it. The UI shows a pseudonymous card reference only.
- **Evidence:** `test_card_numbers_never_exposed` scans API payloads for the PAN pattern.

### D-015 · Priority formula for triage
- **Decision:** weights impact 35, urgency 25, confidence 20, breadth 10, actionability 10, with a strict rank. Recovery status is computed from the as-of date (ongoing → recovering → resolved).
- **Evidence:** operators need one ordered list. The weights are exposed in `triage.py` and will be set from the B1 impact matrix.
- **Would change our mind:** the B1 cost of a missed interruption vs a missed rejection spike.

### D-016 · Explainability: no black box, every day explained (flagged or not)
- **Options:** text explanations only · SHAP on a surrogate model · exact decomposition of the real decision.
- **Decision:** five layers on the *real* models:
  - **L1** exact Shapley values of the score over the detectors (all 2^k coalitions; they add up exactly to the score);
  - **L2** single-day normal ranges per indicator (counterfactual "flagged if ≤ X / ≥ Y");
  - **L3** expected-value formula (level of N listed reference days × weekday × holiday);
  - **L4** TreeSHAP for the Isolation Forest (`shap.TreeExplainer`);
  - **L5** decision trace (open / extend / watch / normal, cold start, holiday, network incident).
  
  Forecasts are explained with LightGBM's exact TreeSHAP (`pred_contrib`). Holiday days get a counterfactual score without the adjustment.
- **Evidence:** tests check that Shapley additivity error is < 1e-6 on all flagged days plus 200 random days, that the forecast SHAP rebuilds P50, and that every sampled day has a decision trace consistent with its flag.
- **Would change our mind:** none expected. If a supervised layer were added, it would get TreeSHAP the same way.

### D-017 · Performance improvements found by held-out validation, with leakage closed
- **Diagnosis** (out-of-fold errors on hidden merchants): 3 generic failure patterns.
  - Slow-starting drops are confirmed late (MER-8410).
  - A single weaker day in the middle of an episode (MER-9151).
  - A threshold tuned too permissively on the training merchants (MER-3223).
- **Decisions:**
  1. **Onset refinement:** after an episode is confirmed, walk back up to 3 days while each day deviates in the same direction with p < 0.1. Network incidents are excluded, because the scan already localises them.
  2. **Gap bridging:** one unflagged day between two flagged days of the same signal joins the episode if it deviates in the same direction (p < 0.1).
  
  Both rules can only grow an existing episode, so they can never create a false episode.
  3. **Threshold learned, not hand-set:** at each run the pipeline picks the opening threshold from `y_train`. Rule: among thresholds with episode precision ≥ 0.6, keep those within 0.01 F1 of the best, then take the centre of that plateau. The "upper edge of the plateau" variant was tried and rejected: on fold 1 it jumped to 80 and missed an episode. The current pick is **55**.
  4. **Engine fully label-free:** weekday factors and NB dispersion are now estimated on robustly trimmed days (3 MAD) instead of days labelled normal. The only use of labels is the threshold.
- **Evidence:**
  - TEST (5-fold out-of-fold, hidden merchants): F1 0.933 → **0.951**; episode precision 0.89 → **1.00**; episode recall **1.00**; per-fold F1 0.88 ± 0.19 → 0.96 ± 0.05.
  - 70/30 split: F1 0.80 → 0.89.
  - TRAIN: F1 0.931 → **0.968**; recall on drops 0.64 → 0.91.
  - The 1 Nov holiday still has 0 flags.
- **Leakage guards (tests):**
  - `test_engine_is_label_free`: identical scores with or without labels.
  - `test_hidden_labels_cannot_influence_training`: flipping the hidden merchants' labels changes neither the threshold nor the supervised predictions.
- **Caveat:** these design iterations were validated on `y_train` (cross-validation). The organisers' hidden test labels were never available and remain the true final test.
