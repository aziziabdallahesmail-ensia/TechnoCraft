# Anomaly-type prediction

Every incident the engine detects is given one of the five official types, a confidence,
and the share of evidence pointing to each type. Code: `backend/src/technocraft_backend/anomaly_typing.py`.

## Why per incident, not per day

`data/y_train_labels.csv` gives **one type per incident** (consecutive anomalous days of one
merchant). A day judged alone can look like another type: inside MER-9151's 8-day
*Sudden activity drop*, two days had almost no transactions and look like an interruption on
their own. Typing day by day (the previous rule) therefore mislabels 3 of the 31 labelled days.

## Method

1. Every detector the engine fuses into its score already stores its evidence (`-log10 p`)
   in `merchant_day_scores.csv`. Each detector is attributed to the type it measures:

   | Evidence | Type |
   | --- | --- |
   | `e_drop`, `w_drop`, `e_drift` (lost volume) | Activity interruption *or* Sudden activity drop (step 2) |
   | `e_amount`, `w_amount` | Unusual amount surge |
   | `e_dec`, `w_dec`, `e_sys` (incl. network-wide rejection incidents) | Rejection rate spike |
   | `e_surge`, `w_surge`, `e_can`, `e_ref`, `e_channel`, `e_iforest` | Atypical volume surge |

2. Lost volume is an **interruption** when at least half of the incident's days are silent
   (no transactions, or at most 10 % of the expected count); otherwise a **drop**.
3. Evidence is summed over the incident. Each type's share is its `type_scores` value; the
   largest is the predicted type and its `type_confidence`. A second type with at least 25 %
   is reported as `type_runner_up` (mixed incident).

No weight is fitted on the labels: with only seven labelled incidents, a trained classifier
could not be evaluated honestly (three types have a single labelled incident).

## Results (labelled training incidents)

| | Previous rule (per day) | Incident typing |
| --- | --- | --- |
| Labelled incidents typed correctly | – | **7 / 7** |
| Labelled days typed correctly | 28 / 31 (90 %) | **31 / 31 (100 %)** |

- **Robustness:** the only tuned value, the silent-day share, gives 7 / 7 for any value
  from 30 % to 100 %.
- **Agreement:** on all 32 engine incidents, the predicted type matches the previous rule;
  what is new is the confidence, the evidence breakdown and the mixed-incident flag.
- **Confidence:** median 82 %, lowest 54 %. Three incidents are mixed: rejection spikes that
  also show unusual volume (two belong to the 5 Nov network-wide e-commerce rejection
  incident, the third is MER-1494 on 12 Nov).

**Limits.** Seven labelled incidents is a small sample, and the test period has no type
labels, so accuracy on new data is not measured. The confidence is a share of evidence,
not a calibrated probability.

## Outputs

`python -m technocraft_backend.anomaly_typing` (from `backend/`, `PYTHONPATH=src`) writes:

- `backend/artifacts/anomaly_types.json`: the evaluation above (confusion tables, sensitivity).
- `backend/outputs/y_pred_anomaly_types.csv`: the type of every test merchant-day, in the
  template's row order (`merchant_id, date, is_anomaly, anomaly_type, type_confidence`;
  `NORMAL` when not flagged).

The official submission `y_pred_anomalies.csv` is unchanged. The API adds `type_confidence`,
`type_scores` and `type_runner_up` to every anomaly; the console shows them on the Anomalies
list and in a *Predicted type* card on each anomaly.
