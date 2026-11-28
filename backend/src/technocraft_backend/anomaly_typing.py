"""Anomaly-type prediction: an incident's official type, how sure, and what else it resembles.

The official labels (``data/y_train_labels.csv``) give one type per *incident* (a run of
consecutive anomalous days of one merchant), not per day: a sudden activity drop can contain
a silent day that looks like an interruption on its own. The type is therefore predicted for
the whole incident, from the evidence of every engine detector over all of its days:

1. Each detector's evidence (``-log10 p``, already computed by the engine and stored in
   ``merchant_day_scores.csv``) is attributed to the official type it measures.
2. Evidence of lost volume goes to *Activity interruption* when at least half of the
   incident's days are silent (no transactions, or at most 10 % of the expected count),
   otherwise to *Sudden activity drop*.
3. The evidence is summed over the incident; each type's share is its ``type_scores`` value,
   the largest share is the predicted type and ``type_confidence``.

No weight is fitted on the labels (there are only seven labelled incidents), so the
evaluation below is not inflated by training on the data it is measured on. The single tuned
value, the silent-day share, gives the same result anywhere between 30 % and 100 %.

Run ``python -m technocraft_backend.anomaly_typing`` to write the evaluation
(``artifacts/anomaly_types.json``) and the per-day type prediction for the test period
(``outputs/y_pred_anomaly_types.csv``). The official submission file is not changed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

TYPES = ("DROP_VOLUME", "INTERRUPTION", "SPIKE_AMOUNT", "SPIKE_DECLINED", "ATYPICAL_SURGE")
NORMAL = "NORMAL"
LOSS = "LOSS"  # lost volume: interruption or drop, decided by the share of silent days

# Engine evidence column -> official type. Same columns the engine fuses into its score
# (ml/pipeline/model.py FUSED_COLS) and the same meaning as its SIGNAL_OF table.
COLUMN_TYPE = {
    "e_drop": LOSS,
    "w_drop": LOSS,
    "e_drift": LOSS,
    "e_amount": "SPIKE_AMOUNT",
    "w_amount": "SPIKE_AMOUNT",
    "e_dec": "SPIKE_DECLINED",
    "w_dec": "SPIKE_DECLINED",
    "e_sys": "SPIKE_DECLINED",  # network-wide rejection incident
    "e_surge": "ATYPICAL_SURGE",
    "w_surge": "ATYPICAL_SURGE",
    "e_can": "ATYPICAL_SURGE",
    "e_ref": "ATYPICAL_SURGE",
    "e_channel": "ATYPICAL_SURGE",
    "e_iforest": "ATYPICAL_SURGE",
}

# Engine signal code -> official type (previous day-level rule, kept for comparison and for
# callers that only know a signal code).
SIGNAL_TO_TYPE = {
    "DROP_VOLUME": "DROP_VOLUME",
    "DRIFT_DOWN": "DROP_VOLUME",
    "INTERRUPTION": "INTERRUPTION",
    "SPIKE_AMOUNT": "SPIKE_AMOUNT",
    "SPIKE_DECLINED": "SPIKE_DECLINED",
    "SURGE_VOLUME": "ATYPICAL_SURGE",
    "ATYPICAL": "ATYPICAL_SURGE",
    "SPIKE_CANCELLED": "ATYPICAL_SURGE",
    "SPIKE_REFUNDED": "ATYPICAL_SURGE",
    "CHANNEL_SHIFT": "ATYPICAL_SURGE",
}

SILENT_RATIO = 0.1  # a day is silent at or below 10 % of its expected transactions
INTERRUPTION_SHARE = 0.5  # share of silent days that makes lost volume an interruption
MIXED_SHARE = 0.25  # a runner-up type with at least this share is reported as mixed


def signal_type(signal) -> str:
    return SIGNAL_TO_TYPE.get(signal, "ATYPICAL_SURGE")


def _silent(days: pd.DataFrame) -> pd.Series:
    n = days["n_tx"].fillna(0)
    return (n == 0) | (n <= SILENT_RATIO * days["exp_n_tx"].fillna(0))


def _evidence(days: pd.DataFrame) -> pd.DataFrame:
    """Non-negative evidence per day, one column per type family (LOSS not yet split)."""
    out = pd.DataFrame(0.0, index=days.index, columns=[LOSS, *TYPES[2:]])
    for column, kind in COLUMN_TYPE.items():
        if column in days:
            out[kind] += pd.to_numeric(days[column], errors="coerce").fillna(0).clip(lower=0)
    return out


def _scores(evidence: pd.Series, silent_share: float, threshold: float) -> dict[str, float]:
    raw = dict.fromkeys(TYPES, 0.0)
    raw["INTERRUPTION" if silent_share >= threshold else "DROP_VOLUME"] = float(evidence[LOSS])
    for kind in TYPES[2:]:
        raw[kind] = float(evidence[kind])
    total = sum(raw.values())
    if total <= 0:
        return {**dict.fromkeys(TYPES, 0.0), "ATYPICAL_SURGE": 1.0}
    return {kind: value / total for kind, value in raw.items()}


def _summary(scores: dict[str, float], silent_days: int, days: int) -> dict:
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (best, confidence), (second, second_share) = ranked[0], ranked[1]
    return {
        "anomaly_type": best,
        "type_confidence": round(confidence, 4),
        "type_scores": {kind: round(share, 4) for kind, share in scores.items()},
        "type_runner_up": second if second_share >= MIXED_SHARE else None,
        "silent_days": int(silent_days),
        "typed_days": int(days),
    }


def type_incidents(
    days: pd.DataFrame, key: str = "episode_id", threshold: float = INTERRUPTION_SHARE
) -> pd.DataFrame:
    """One row per incident (indexed by ``key``) with its predicted type and type scores."""
    days = days[days[key].notna()]
    if days.empty:
        return pd.DataFrame(columns=list(_summary(dict.fromkeys(TYPES, 0.2), 0, 0)))
    evidence = _evidence(days)
    silent = _silent(days)
    rows = {}
    for incident, idx in days.groupby(key).groups.items():
        share = float(silent.loc[idx].mean())
        scores = _scores(evidence.loc[idx].sum(), share, threshold)
        rows[incident] = _summary(scores, int(silent.loc[idx].sum()), len(idx))
    return pd.DataFrame.from_dict(rows, orient="index")


def type_days(days: pd.DataFrame) -> pd.Series:
    """Type of each single day judged alone (used for the day-by-day timeline)."""
    evidence = _evidence(days)
    silent = _silent(days)
    return pd.Series(
        [
            _summary(_scores(evidence.loc[i], float(silent.loc[i]), 1.0), 0, 1)["anomaly_type"]
            for i in days.index
        ],
        index=days.index,
        dtype=object,
    )


# ------------------------------------------------------------------ evaluation
def labelled_incidents(scores: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """Scored days of every labelled anomaly, grouped into labelled incidents (``label_run``)."""
    merged = scores.merge(
        labels.rename(columns={"is_anomaly": "label_is_anomaly", "anomaly_type": "label"}),
        on=["merchant_id", "date"],
    )
    lab = merged[merged.label_is_anomaly == 1].sort_values(["merchant_id", "date"]).copy()
    gap = pd.to_datetime(lab["date"]).diff().dt.days != 1
    new = (lab.merchant_id != lab.merchant_id.shift()) | gap | (lab.label != lab.label.shift())
    lab["label_run"] = "LAB-" + new.cumsum().astype(str).str.zfill(3)
    return lab


def _confusion(truth: pd.Series, pred: pd.Series) -> dict:
    table = pd.crosstab(truth, pred).reindex(index=list(TYPES), columns=list(TYPES), fill_value=0)
    return {t: {p: int(table.loc[t, p]) for p in TYPES} for t in TYPES}


def evaluate(scores: pd.DataFrame, labels: pd.DataFrame) -> dict:
    lab = labelled_incidents(scores, labels)
    typed = type_incidents(lab, key="label_run")
    truth = lab.groupby("label_run").label.first()
    inc_pred = typed.anomaly_type.reindex(truth.index)
    day_new = lab.label_run.map(typed.anomaly_type)
    day_rule = lab.signal.map(signal_type)
    sensitivity = {
        f"{t:.1f}": float(
            (type_incidents(lab, "label_run", t).anomaly_type.reindex(truth.index) == truth).mean()
        )
        for t in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
    }
    flagged = scores[scores.is_anomaly == 1]
    engine = type_incidents(flagged)
    previous = flagged.groupby("episode_id").signal.agg(lambda s: signal_type(s.mode().iloc[0]))
    agree = engine.anomaly_type.reindex(previous.index) == previous
    return {
        "method": "evidence attribution over the whole incident (no weights fitted on labels)",
        "labelled_incidents": int(len(truth)),
        "labelled_days": int(len(lab)),
        "incident_accuracy": float((inc_pred == truth).mean()),
        "day_accuracy": float((day_new == lab.label).mean()),
        "previous_rule_day_accuracy": float((day_rule == lab.label).mean()),
        "confusion_incidents": _confusion(truth, inc_pred),
        "confusion_days_previous_rule": _confusion(lab.label, day_rule),
        "interruption_share_sensitivity": sensitivity,
        "incidents": [
            {
                "incident": run,
                "merchant_id": lab.loc[lab.label_run == run, "merchant_id"].iloc[0],
                "start": lab.loc[lab.label_run == run, "date"].min(),
                "end": lab.loc[lab.label_run == run, "date"].max(),
                "label": truth[run],
                **typed.loc[run].to_dict(),
            }
            for run in truth.index
        ],
        "engine_incidents": int(len(engine)),
        "engine_agreement_with_previous_rule": float(agree.mean()) if len(agree) else None,
        "engine_confidence": {
            "median": float(engine.type_confidence.median()) if len(engine) else None,
            "min": float(engine.type_confidence.min()) if len(engine) else None,
            "mixed": int(engine.type_runner_up.notna().sum()) if len(engine) else 0,
        },
    }


def predictions(scores: pd.DataFrame, template: pd.DataFrame) -> pd.DataFrame:
    """Type of every test merchant-day, in the official template's row order."""
    typed = type_incidents(scores[scores.is_anomaly == 1])
    rows = template[["merchant_id", "date"]].merge(
        scores[["merchant_id", "date", "is_anomaly", "episode_id"]],
        on=["merchant_id", "date"],
        how="left",
        validate="one_to_one",
    )
    flagged = rows.is_anomaly.fillna(0).astype(int) == 1
    kind = rows.episode_id.map(typed.anomaly_type)
    confidence = rows.episode_id.map(typed.type_confidence)
    return pd.DataFrame(
        {
            "merchant_id": rows.merchant_id,
            "date": rows.date,
            "is_anomaly": flagged.astype(int),
            "anomaly_type": kind.where(flagged, NORMAL),
            "type_confidence": confidence.where(flagged),
        }
    )


def main() -> None:
    from .ml import config

    scores = pd.read_csv(config.ARTIFACT_DIR / "merchant_day_scores.csv")
    labels = pd.read_csv(config.TRAIN_Y)
    template = pd.read_csv(config.TEMPLATE)
    report = evaluate(scores, labels)
    out_json = Path(config.ARTIFACT_DIR) / "anomaly_types.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n")
    out_csv = Path(config.OUTPUT_DIR) / "y_pred_anomaly_types.csv"
    predictions(scores, template).to_csv(out_csv, index=False)
    print(
        f"incidents {report['incident_accuracy']:.0%} of {report['labelled_incidents']}, "
        f"days {report['day_accuracy']:.0%} (previous rule "
        f"{report['previous_rule_day_accuracy']:.0%}) -> {out_json.name}, {out_csv.name}"
    )


if __name__ == "__main__":
    main()
