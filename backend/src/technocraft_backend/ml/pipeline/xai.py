"""Explainability layer — nothing is a black box.

Every merchant-day (flagged OR not) can be decomposed level by level:

  L1  score  -> detectors      exact Shapley values of the fusion function
                               (they add up exactly to the anomaly score; baseline = a day
                               with no evidence = score 0)
  L2  detector -> data         observed vs expected + the *normal range* of each indicator
                               for that very day (counterfactual: "would be flagged if ...")
  L3  expected -> components   level (median of N listed normal days) x weekday x holiday
  L4  Isolation Forest         TreeSHAP over its 9 input features (shap.TreeExplainer)
  L5  decision                 the exact rule that produced the yes/no (open / extend / watch /
                               normal, cold start, holiday, network incident)
  +   forecast (E1)            LightGBM native TreeSHAP (pred_contrib) per predicted day
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from .. import config
from .detector import _betabin_sf, _ev, _nb
from .model import XAI_COLS, IF_FEATURES, evidence_from_score, fused_evidence, score_from_evidence

DETECTOR_LABEL = {
    "e_drop": "Activity drop (today)", "w_drop": "Activity drop (several days)",
    "e_surge": "Activity surge (today)", "w_surge": "Activity surge (several days)",
    "e_amount": "Value surge (today)", "w_amount": "Value surge (several days)",
    "e_dec": "Rejections (today, incl. per channel)", "w_dec": "Rejections (several days)",
    "e_sys": "Network incident membership", "e_can": "Cancellations", "e_ref": "Refunds",
    "e_channel": "Channel-mix change", "e_drift": "Gradual drift", "e_iforest": "Isolation Forest (atypical profile)",
    "e_deep": "Deep-ensemble consensus (AutoEncoder · VAE · Transformer · k-NN · MCD)",
}
IF_LABEL = {
    "lr_n": "Activity vs expected", "lr_amt": "Value vs expected", "z_ticket_c": "Average ticket vs usual",
    "dec_excess": "Rejection rate above usual", "can_excess": "Cancellation rate above usual",
    "ref_excess": "Refund rate above usual", "e_channel": "Channel-mix change",
    "active_ratio": "Active hours vs expected", "cards_ratio": "Distinct cards per payment",
}
FC_LABEL = {
    "h": "Days ahead", "dow_target": "Day of week", "weekend_target": "Weekend", "holiday_target": "Public holiday",
    "lag_same_dow": "Same weekday last week", "mean7": "Last 7-day average", "median28": "28-day median level",
    "trend": "Recent trend (7d vs 28d)", "zero_days7": "Zero-activity days (last 7)", "age": "Merchant age (days)",
    "cat_code": "Category", "dec_rate7": "Rejection rate (last 7 days)",
}


# --------------------------------------------------------------------------- L1
def _fused_score(ev: np.ndarray) -> np.ndarray:
    """Exactly model.fuse(): ev has shape (m, len(XAI_COLS)) (detectors + deep-consensus term)."""
    return score_from_evidence(fused_evidence(ev))


def shapley_score(row) -> dict:
    """Exact Shapley values of the anomaly score over the detectors (2^k coalitions)."""
    vals = np.array([max(float(row.get(c, 0) or 0), 0.0) for c in XAI_COLS])
    players = [i for i, v in enumerate(vals) if v > 0.02]
    k = len(players)
    full = float(_fused_score(vals[None, :])[0])
    contrib = {}
    if k:
        masks = np.array([[(m >> j) & 1 for j in range(k)] for m in range(2 ** k)], dtype=bool)
        X = np.zeros((2 ** k, len(XAI_COLS)))
        X[:, players] = masks * vals[players]
        v = _fused_score(X)
        sizes = masks.sum(1)
        fact = [math.factorial(i) for i in range(k + 1)]
        for j, p in enumerate(players):
            without = ~masks[:, j]
            idx = np.where(without)[0]
            with_idx = idx + (1 << j)
            w = np.array([fact[s] * fact[k - s - 1] / fact[k] for s in sizes[idx]])
            contrib[XAI_COLS[p]] = float((w * (v[with_idx] - v[idx])).sum())
    items = [dict(detector=c, label=DETECTOR_LABEL[c], evidence=round(float(vals[XAI_COLS.index(c)]), 3),
                  contribution=round(phi, 3)) for c, phi in contrib.items()]
    items.sort(key=lambda x: -abs(x["contribution"]))
    return dict(base=0.0, score=round(full, 3), contributions=items,
                additivity_error=round(abs(sum(contrib.values()) - full), 6))


# --------------------------------------------------------------------------- L2 + L3
def _count_range(mu: float, alpha: float, e_star: float):
    p_star = 10 ** (-e_star)
    nb = _nb(mu, alpha)
    hi_n = int(max(mu * 4 + 40, 60))
    ns = np.arange(0, hi_n)
    low_ok = nb.cdf(ns) <= p_star
    high_ok = nb.sf(ns - 1) <= p_star
    low = int(ns[low_ok].max()) if low_ok.any() else None      # flagged as drop if n <= low
    high = int(ns[high_ok].min()) if high_ok.any() else None   # flagged as surge if n >= high
    return low, high


def _rate_threshold(n: int, p0: float, e_star: float):
    """Smallest count k (out of n) that would be flagged; None if n is too small."""
    for k in range(1, n + 1):
        if _betabin_sf(k, n, p0, config.BETABIN_CONCENTRATION) <= 10 ** (-e_star):
            return k
    return None


def normal_ranges(row, alpha: float) -> list[dict]:
    e_star = evidence_from_score(config.THRESHOLD_OPEN)
    out = []
    n = int(row["n_tx"])
    mu = float(row["exp_n_tx"])
    low, high = _count_range(mu, alpha, e_star)
    lo_txt = (low + 1) if low is not None else 0
    out.append(dict(indicator="Transactions", observed=n, expected=round(mu, 1),
                    normal_from=lo_txt, normal_to=(high - 1) if high is not None else None,
                    inside=bool((low is None or n > low) and (high is None or n < high)),
                    rule=(f"flagged as a drop if ≤ {low}" if low is not None else "even 0 would not be significant on a single day — only several consecutive low days can be")
                         + (f", as a surge if ≥ {high}" if high is not None else "")))
    if n > 0:
        k = _rate_threshold(n, float(row["exp_dec_rate"]), e_star)
        out.append(dict(indicator="Rejected payments", observed=int(row["n_dec"]), expected=round(row["exp_dec_rate"] * n, 2),
                        normal_from=0, normal_to=(k - 1) if k else n, inside=bool(k is None or row["n_dec"] < k),
                        rule=f"flagged if ≥ {k} of {n} payments are rejected (usual rate {row['exp_dec_rate']:.1%})" if k
                        else f"with only {n} payments, no number of rejections is significant on its own"))
        k2 = _rate_threshold(n, float(row["exp_can_rate"]), e_star)
        out.append(dict(indicator="Cancelled payments", observed=int(row["n_can"]), expected=round(row["exp_can_rate"] * n, 2),
                        normal_from=0, normal_to=(k2 - 1) if k2 else n, inside=bool(k2 is None or row["n_can"] < k2),
                        rule=f"flagged if ≥ {k2} of {n} payments are cancelled" if k2 else "not significant at this volume"))
    z_star = float(stats.norm.isf(10 ** (-e_star)))
    v_thr = math.expm1(math.log1p(float(row["exp_amt_acc"])) + z_star * float(row["sd_amt"]))
    t_thr = (math.exp(math.log(row["exp_ticket"]) + z_star * float(row["sd_ticket"]))
             if row.get("exp_ticket") and not pd.isna(row["exp_ticket"]) else None)
    obs_t = row.get("obs_ticket")
    out.append(dict(indicator="Accepted value (DZD)", observed=round(float(row["amt_acc"])), expected=round(float(row["exp_amt_acc"])),
                    normal_from=0, normal_to=round(v_thr), inside=not bool(row["amt_acc"] >= v_thr and t_thr and obs_t and obs_t >= t_thr),
                    rule=f"flagged if value ≥ {v_thr:,.0f} DZD AND average ticket (excluding the largest payment) ≥ "
                         f"{t_thr:,.0f} DZD" if t_thr else f"flagged if value ≥ {v_thr:,.0f} DZD"))
    return out


def expected_breakdown(row) -> dict:
    mode = row["baseline_mode"]
    ref = (f"median of {int(row['baseline_days'])} normal days"
           + (f" ({pd.Timestamp(row['ref_from']):%d %b} → {pd.Timestamp(row['ref_to']):%d %b})" if isinstance(row.get("ref_from"), pd.Timestamp) else ""))
    if mode == "warm_up":
        ref = "median of the merchant's first 14 days (start of data)"
    if mode == "cold_start":
        ref = f"new merchant: own {int(row['baseline_days'])} day(s) blended with the median of its category peers"
    return dict(
        mode=mode, reference=ref,
        transactions=dict(level=round(float(row["level_n"]), 2), weekday_factor=float(row["dow_factor"]),
                          holiday_factor=float(row["holiday_factor"]), expected=round(float(row["exp_n_tx"]), 2),
                          formula=f"{row['level_n']:.2f} × {row['dow_factor']:.2f} (weekday) × {row['holiday_factor']:.2f} (holiday) = {row['exp_n_tx']:.2f}"),
        value=dict(level=round(float(row["level_amt"])), expected=round(float(row["exp_amt_acc"])),
                   formula=f"{row['level_amt']:,.0f} × {row['dow_factor']:.2f} × {row['holiday_factor']:.2f} = {row['exp_amt_acc']:,.0f} DZD"),
        rejection_rate=dict(expected=round(float(row["exp_dec_rate"]), 4),
                            formula="(rejections in last 28 normal days + 60 × network rate) / (payments in those days + 60)"),
    )


# --------------------------------------------------------------------------- L4
class IFExplainer:
    def __init__(self, iso, train_X: pd.DataFrame):
        self.iso = iso
        self.ok = False
        try:
            import shap
            self.ex = shap.TreeExplainer(iso)
            self.base = float(np.ravel(self.ex.expected_value)[0])
            self.ok = True
        except Exception as e:  # shap missing -> section is omitted, never faked
            self.err = str(e)
        self.global_importance = None
        if self.ok:
            sample = train_X.sample(min(300, len(train_X)), random_state=config.SEED)
            sv = self.ex.shap_values(sample[IF_FEATURES].fillna(0))
            self.global_importance = sorted(
                [dict(feature=f, label=IF_LABEL[f], mean_abs=round(float(np.abs(sv[:, i]).mean()), 4))
                 for i, f in enumerate(IF_FEATURES)], key=lambda x: -x["mean_abs"])

    def explain(self, row) -> dict | None:
        if not self.ok:
            return None
        x = pd.DataFrame([[row.get(f, 0) for f in IF_FEATURES]], columns=IF_FEATURES).fillna(0)
        sv = np.ravel(self.ex.shap_values(x))
        # SHAP explains the average isolation-path length: shorter = easier to isolate = more atypical.
        items = [dict(feature=f, label=IF_LABEL[f], value=round(float(x[f].iloc[0]), 4),
                      push_to_atypical=round(float(-sv[i]), 4)) for i, f in enumerate(IF_FEATURES)]
        items.sort(key=lambda d: -abs(d["push_to_atypical"]))
        return dict(base_path_length=round(self.base, 3), path_length=round(self.base + float(sv.sum()), 3),
                    evidence=round(float(row.get("e_iforest", 0)), 3), features=items)


# --------------------------------------------------------------------------- L5
def decision_trace(row, merchant_rows: pd.DataFrame) -> list[dict]:
    from .model import SIGNAL_OF
    thr = config.THRESHOLD_OPEN + (config.COLD_START_EXTRA if row["baseline_mode"] == "cold_start" else 0)
    s = float(row["anomaly_score"])
    steps = []
    if row["baseline_mode"] == "cold_start":
        steps.append(dict(rule="cold_start", text=f"New merchant: opening threshold raised to {thr:.0f} (instead of {config.THRESHOLD_OPEN:.0f})."))
    if isinstance(row.get("holiday"), str):
        steps.append(dict(rule="holiday", text=f"Public holiday '{row['holiday']}': expected activity multiplied by {row['holiday_factor']:.2f}, "
                                                "the ratio measured on similar merchants the same day."))
    if isinstance(row.get("incident_id"), str):
        steps.append(dict(rule="network", text=f"Member of network incident {row['incident_id']}: shared-cause evidence added."))
    fr = row.get("flag_reason")
    if row["is_anomaly"] == 1 and fr == "onset":
        nxt = merchant_rows[(merchant_rows.is_anomaly == 1) & (merchant_rows.date > row["date"])].date.min()
        steps.append(dict(rule="onset", text=f"Score {s:.1f} is below the threshold, but this day already deviates significantly "
                                             f"(p < 0.1) in the same direction as the episode confirmed on {pd.Timestamp(nxt):%Y-%m-%d} → "
                                             "ANOMALY (start of the episode, found by onset refinement)."))
    elif row["is_anomaly"] == 1 and fr == "bridge":
        steps.append(dict(rule="bridge", text=f"Score {s:.1f} is below the threshold, but the day sits between two flagged days of the "
                                              "same episode and still deviates significantly (p < 0.1) in the same direction → "
                                              "ANOMALY (the incident did not stop for one day)."))
    elif row["is_anomaly"] == 1 and fr == "open":
        se = float(row.get("score_engine", s) if not pd.isna(row.get("score_engine", s)) else s)
        if se >= thr:
            steps.append(dict(rule="open", text=f"Statistical score {se:.1f} ≥ opening threshold {thr:.0f} → ANOMALY."
                                                + (f" (The deep-ensemble consensus raises the final score to {s:.1f}.)" if s > se + 0.05 else "")))
        else:
            thr_h = config.THRESHOLD_HYBRID + (config.COLD_START_EXTRA if row["baseline_mode"] == "cold_start" else 0)
            steps.append(dict(rule="open", text=f"Statistical score {se:.1f} is below {thr:.0f}, but the deep-ensemble consensus "
                                                f"(AutoEncoder, VAE, Transformer, k-NN and MCD trained on normal days agree the day is "
                                                f"unusual, +{float(row.get('e_deep', 0)):.1f} evidence) lifts it to {s:.1f} ≥ hybrid "
                                                f"threshold {thr_h:.0f} → ANOMALY."))
    elif row["is_anomaly"] == 1:
        fam = config.SIGNALS.get(row["signal"], ("", ""))[1]
        nb = merchant_rows[(merchant_rows.is_anomaly == 1) & ((merchant_rows.date - row["date"]).abs() == pd.Timedelta(days=1))]
        nd = ", ".join(nb.date.dt.strftime("%Y-%m-%d"))
        steps.append(dict(rule="extend", text=f"Score {s:.1f} is below {thr:.0f} but ≥ {config.THRESHOLD_EXTEND:.0f}, and the adjacent day ({nd}) "
                                              f"is flagged with the same kind of signal ({fam}) → ANOMALY (continuation of the episode)."))
    elif s >= config.THRESHOLD_EXTEND:
        steps.append(dict(rule="watch", text=f"Score {s:.1f} is between {config.THRESHOLD_EXTEND:.0f} and {thr:.0f} and no adjacent day "
                                             f"carries the same signal → NOT an anomaly (watch level)."))
    else:
        steps.append(dict(rule="normal", text=f"Score {s:.1f} < {config.THRESHOLD_EXTEND:.0f} → NOT an anomaly: every indicator is within its normal range for this day."))
    return steps


def holiday_counterfactual(row, alpha: float) -> dict | None:
    hf = float(row["holiday_factor"])
    if abs(hf - 1) < 1e-6:
        return None
    mu0 = float(row["exp_n_tx"]) / hf
    n = int(row["n_tx"])
    e0 = _ev(_nb(mu0, alpha).cdf(n)) if n < mu0 else 0.0
    ev = np.array([[max(float(row.get(c, 0) or 0), 0) for c in XAI_COLS]])
    ev[0, XAI_COLS.index("e_drop")] = max(ev[0, XAI_COLS.index("e_drop")], e0)
    s0 = float(_fused_score(ev)[0])
    return dict(expected_without=round(mu0, 1), score_without=round(s0, 1), score_with=round(float(row["anomaly_score"]), 1),
                text=f"Without the holiday adjustment, about {mu0:.0f} transactions would have been expected and the score "
                     f"would be {s0:.0f} instead of {row['anomaly_score']:.0f}.")


def explain_day(row, merchant_rows, alpha, if_explainer: IFExplainer | None) -> dict:
    sh = shapley_score(row)
    ranges = normal_ranges(row, alpha)
    trace = decision_trace(row, merchant_rows)
    flagged = int(row["is_anomaly"]) == 1
    if flagged:
        top = sh["contributions"][0] if sh["contributions"] else None
        why = (f"Flagged mainly because of '{top['label']}' (+{top['contribution']:.1f} of the {sh['score']:.0f} points)." if top else "")
    else:
        outside = [r for r in ranges if not r["inside"]]
        why = ("Not flagged: " + ("every indicator is inside its normal range for this day — "
               + "; ".join(f"{r['indicator'].lower()} {r['observed']} (normal {r['normal_from']}–{r['normal_to']})" for r in ranges[:2])
               if not outside else "some indicators are outside their single-day range but the combined score stays below the threshold")
               + f". Score {sh['score']:.0f} vs threshold {config.THRESHOLD_OPEN:.0f}"
               + (f"; strongest push: '{sh['contributions'][0]['label']}' (+{sh['contributions'][0]['contribution']:.1f})" if sh["contributions"] else "")
               + ".")
    note = ("Ranges are for a single day at the opening threshold. A day inside them can still be flagged through "
            "multi-day evidence, a network incident or continuation of an adjacent anomaly (see the decision trace).")
    return dict(why=why, shapley=sh, normal_ranges=ranges, ranges_note=note, expected_breakdown=expected_breakdown(row), decision_trace=trace,
                isolation_forest=if_explainer.explain(row) if if_explainer else None,
                holiday_counterfactual=holiday_counterfactual(row, alpha))


def global_detector_importance(daily: pd.DataFrame) -> list[dict]:
    rows = daily[daily.is_anomaly == 1]
    acc: dict[str, list] = {}
    for _, r in rows.iterrows():
        for c in shapley_score(r)["contributions"]:
            acc.setdefault(c["detector"], []).append(c["contribution"])
    out = [dict(detector=k, label=DETECTOR_LABEL[k], mean_contribution=round(float(np.sum(v) / max(len(rows), 1)), 3),
                days_involved=len(v)) for k, v in acc.items()]
    return sorted(out, key=lambda x: -x["mean_contribution"])
