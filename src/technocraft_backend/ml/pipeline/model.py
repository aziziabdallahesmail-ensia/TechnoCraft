"""Decision layer: fuse evidence -> anomaly score -> episodes -> type & criticality.

score (0..100) = 100 * (1 - exp(-E / 5)) where E is the fused evidence in
-log10(p) units. E = 4.6 (p ~ 2.5e-5) -> score 60 = threshold to open an episode.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .. import config
from .detector import EV_COLS

WIN_COLS = ["w_drop", "w_surge", "w_dec", "w_amount"]
SYSTEMIC_MEMBER_BOOST = 2.0  # prior given by a confirmed network incident (D-009)

# evidence column -> signal code
SIGNAL_OF = {
    "e_drop": "DROP_VOLUME", "w_drop": "DROP_VOLUME", "e_surge": "SURGE_VOLUME", "w_surge": "SURGE_VOLUME",
    "e_amount": "SPIKE_AMOUNT", "w_amount": "SPIKE_AMOUNT", "e_dec": "SPIKE_DECLINED", "w_dec": "SPIKE_DECLINED",
    "e_sys": "SPIKE_DECLINED", "e_can": "SPIKE_CANCELLED", "e_ref": "SPIKE_REFUNDED",
    "e_channel": "CHANNEL_SHIFT", "e_drift": "DRIFT_DOWN", "e_iforest": "ATYPICAL",
}
FUSED_COLS = EV_COLS + WIN_COLS + ["e_sys", "e_iforest"]
# Deep-ensemble consensus (pipeline/zoo.py): an ADDITIVE corroboration term, not a competing detector —
# it never becomes the primary signal (explanations stay grounded in the statistical indicators).
BOOST_COL = "e_deep"
XAI_COLS = FUSED_COLS + [BOOST_COL]


def fused_evidence(ev: np.ndarray) -> np.ndarray:
    """ev: (m, len(XAI_COLS)) non-negative evidence. Strongest detector + small corroboration by a
    second family + the deep-consensus term; capped. Shared by fuse() and the exact Shapley explainer."""
    ev = np.clip(ev, 0, None)
    core = np.sort(ev[:, :-1], axis=1)
    E = core[:, -1] + 0.15 * np.clip(core[:, -2] - 1.3, 0, None) + ev[:, -1]
    return np.minimum(E, config.EVIDENCE_CAP)


def deep_term(consensus, weight=None, floor=None) -> np.ndarray:
    weight = config.DEEP_WEIGHT if weight is None else weight
    floor = config.DEEP_FLOOR if floor is None else floor
    return weight * np.clip(np.asarray(consensus, float) - floor, 0, None)

IF_FEATURES = ["lr_n", "lr_amt", "z_ticket_c", "dec_excess", "can_excess", "ref_excess", "e_channel",
               "active_ratio", "cards_ratio"]


def score_from_evidence(E):
    return 100.0 * (1.0 - np.exp(-np.asarray(E, dtype=float) / 5.0))


def evidence_from_score(s: float) -> float:
    return -5.0 * math.log(1 - s / 100.0)


def add_context_features(res: pd.DataFrame) -> pd.DataFrame:
    r = res
    r["lr_n"] = np.log((r.n_tx + 1) / (r.exp_n_tx + 1))
    r["lr_amt"] = np.log((r.amt_acc + 1000) / (r.exp_amt_acc + 1000))
    r["z_ticket_c"] = r.z_ticket.clip(-6, 6).fillna(0)
    rate = lambda k: r[k] / r.n_tx.clip(lower=1)
    r["dec_excess"] = rate("n_dec") - r.exp_dec_rate
    r["can_excess"] = rate("n_can") - r.exp_can_rate
    r["ref_excess"] = rate("n_ref") - r.exp_ref_rate
    exp_active = 24 * (1 - np.exp(-r.exp_n_tx / 24))
    r["active_ratio"] = np.log((r.active_hours + 1) / (exp_active + 1))
    r["cards_ratio"] = r.n_cards / r.n_tx.clip(lower=1)
    return r


def fit_isolation_forest(res: pd.DataFrame, merchants=None):
    """merchants: optional subset used for fitting (held-out evaluation fits on training merchants only)."""
    train = res[(res.split == "train") & (res.baseline_mode != "cold_start")]
    if merchants is not None:
        train = train[train.merchant_id.isin(merchants)]
    iso = IsolationForest(n_estimators=400, max_samples=256, contamination="auto", random_state=config.SEED)
    iso.fit(train[IF_FEATURES].fillna(0))
    ref_scores = np.sort(-iso.score_samples(train[IF_FEATURES].fillna(0)))
    return iso, ref_scores


def iforest_evidence(res, iso, ref_scores):
    s = -iso.score_samples(res[IF_FEATURES].fillna(0))
    # empirical p-value against the training distribution (conformal-style)
    n = len(ref_scores)
    ge = n - np.searchsorted(ref_scores, s, side="left")
    p = (ge + 1) / (n + 1)
    # evidence beyond what is "ordinary": weak by design (max ~3.3), a supporting signal
    return np.clip(-np.log10(p), 0, None)


def apply_systemic(res: pd.DataFrame, members: pd.DataFrame, incidents: list[dict]) -> pd.DataFrame:
    res["e_sys"] = 0.0
    res["incident_id"] = None
    if members.empty:
        return res
    net = {i["incident_id"]: i["network_evidence"] for i in incidents}
    m = members[members.impacted].copy()
    m["e_sys"] = [min(net[i], e + SYSTEMIC_MEMBER_BOOST) for i, e in zip(m.incident_id, m.member_evidence)]
    m = m.sort_values("e_sys").drop_duplicates(["merchant_id", "date"], keep="last")
    res = res.drop(columns=["e_sys", "incident_id"]).merge(
        m[["merchant_id", "date", "e_sys", "incident_id"]], on=["merchant_id", "date"], how="left")
    res["e_sys"] = res.e_sys.fillna(0.0)
    return res


def fuse(res: pd.DataFrame, deep_weight=None) -> pd.DataFrame:
    """deep_weight: weight of the deep-consensus term (None = config.DEEP_WEIGHT, learned from y_train).
    Two scores are kept: `score_engine` (statistical detectors only) and `anomaly_score` (+ deep term)."""
    ev = res[FUSED_COLS].clip(lower=0)
    cons = res["deep_consensus"].fillna(0).to_numpy() if "deep_consensus" in res else np.zeros(len(res))
    boost = deep_term(cons, deep_weight)
    if "holiday" in res:
        # y_train contains no public holiday: the deep members never saw one, so their notion of "normal"
        # does not cover it (out of distribution). Holidays are judged by the holiday-aware engine alone.
        boost = np.where(res.holiday.notna().to_numpy(), 0.0, boost)
    res[BOOST_COL] = boost
    E = ev.to_numpy()
    res["score_engine"] = score_from_evidence(fused_evidence(np.column_stack([E, np.zeros(len(res))]))).round(3)
    # support: a second, *different* family of evidence adds a little (corroboration)
    res["evidence"] = fused_evidence(np.column_stack([E, boost]))
    res["anomaly_score"] = score_from_evidence(res.evidence).round(3)
    res["primary_col"] = ev.idxmax(axis=1)
    res["signal"] = res.primary_col.map(SIGNAL_OF)
    inter = (res.signal == "DROP_VOLUME") & ((res.n_tx == 0) | (res.n_tx <= 0.1 * res.exp_n_tx))
    res.loc[inter, "signal"] = "INTERRUPTION"
    return res


ONSET_MAX_DAYS = 3   # how far back an episode's onset can be refined
CONT_EVIDENCE = 1.0  # a day added by onset/bridge must itself be significant at p < 0.1


def _deviates(fam: str, sig: str, r) -> bool:
    """Same-direction deviation test for a given signal family (used only next to a confirmed episode)."""
    if sig in ("DROP_VOLUME", "INTERRUPTION", "DRIFT_DOWN", "CHANNEL_SHIFT"):
        return r.n_tx <= 0.8 * r.exp_n_tx and max(r.e_drop, r.w_drop) >= CONT_EVIDENCE
    if sig == "SURGE_VOLUME":
        return r.n_tx >= 1.25 * r.exp_n_tx and max(r.e_surge, r.w_surge) >= CONT_EVIDENCE
    if sig == "SPIKE_AMOUNT":
        return (r.z_amount if not pd.isna(r.z_amount) else 0) > 0.5 and max(r.e_amount, r.w_amount) >= CONT_EVIDENCE
    if sig == "SPIKE_DECLINED":
        return r.n_dec / max(r.n_tx, 1) > 2 * r.exp_dec_rate and max(r.e_dec, r.w_dec) >= CONT_EVIDENCE
    if sig == "SPIKE_CANCELLED":
        return r.n_can / max(r.n_tx, 1) > 2 * r.exp_can_rate and r.e_can >= CONT_EVIDENCE
    return False


def _same_side(sig: str, r) -> bool:
    """Is the day on the same side of its expected value as an episode of signal `sig`? (no significance
    required) — separates a gap INSIDE an incident from the recovery day right AFTER it."""
    n = max(r.n_tx, 1)
    if sig in ("DROP_VOLUME", "INTERRUPTION", "DRIFT_DOWN", "CHANNEL_SHIFT"):
        return r.n_tx < r.exp_n_tx
    if sig == "SURGE_VOLUME":
        return r.n_tx > r.exp_n_tx
    if sig == "SPIKE_AMOUNT":
        return r.amt_acc > r.exp_amt_acc
    if sig == "SPIKE_DECLINED":
        return r.n_dec / n > r.exp_dec_rate
    if sig == "SPIKE_CANCELLED":
        return r.n_can / n > r.exp_can_rate
    if sig == "SPIKE_REFUNDED":
        return r.n_ref / n > r.exp_ref_rate
    return False


def decide(res: pd.DataFrame, open_thr=None, extend_thr=None, refine: bool = True, hybrid_thr=None) -> pd.DataFrame:
    """Hysteresis: open an episode at a high score, extend it to adjacent days at a lower one.
    Opening is a UNION of two paths, so the deep consensus can only ADD detections, never remove one:
      * engine path — statistical score (`score_engine`) >= open_thr (the engine's own threshold);
      * hybrid path — on days the deep consensus contributes, the boosted score >= hybrid_thr
                      (a stricter threshold, learned jointly with the deep weight).
    Then (refine=True) two continuity rules that can only grow an EXISTING episode, never create one:
      * onset  — walk back up to 3 days before a confirmed episode while the day already deviates
                 in the same direction (slow-starting incidents are confirmed late);
      * bridge — a single unflagged day between two flagged days of the same signal joins the
                 episode if it still deviates in the same direction (incidents rarely pause for a day)."""
    open_thr = config.THRESHOLD_OPEN if open_thr is None else open_thr
    extend_thr = config.THRESHOLD_EXTEND if extend_thr is None else extend_thr
    res = res.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    hybrid_thr = config.THRESHOLD_HYBRID if hybrid_thr is None else hybrid_thr
    cold = res.baseline_mode.eq("cold_start").to_numpy()
    thr = np.where(cold, open_thr + config.COLD_START_EXTRA, open_thr)
    thr_h = np.where(cold, hybrid_thr + config.COLD_START_EXTRA, hybrid_thr)
    sc = res.anomaly_score.to_numpy()
    sc_eng = res.score_engine.to_numpy() if "score_engine" in res else sc
    boosted = res[BOOST_COL].to_numpy() > 0 if BOOST_COL in res else np.zeros(len(res), bool)
    opened = (sc_eng >= thr) | (boosted & (sc >= thr_h))
    flag = opened.copy()
    fam = res.signal.map(lambda s: config.SIGNALS.get(s, ("", "x"))[1]).to_numpy()
    mer = res.merchant_id.to_numpy()
    sig_all = res.signal.to_numpy()
    rows_all = None
    changed = True
    while changed:
        changed = False
        for i in range(len(res)):
            if flag[i] or sc[i] < extend_thr:
                continue
            deep_only = sc_eng[i] < extend_thr     # reaches the extension level only thanks to the deep term
            for j in (i - 1, i + 1):
                if 0 <= j < len(res) and mer[j] == mer[i] and flag[j] and fam[j] == fam[i]:
                    if deep_only:
                        rows_all = rows_all or list(res.itertuples(index=False))
                        if not _same_side(sig_all[j], rows_all[i]):
                            continue
                    flag[i] = True
                    changed = True
                    break
    reason = np.where(opened, "open", np.where(flag, "extend", None)).astype(object)
    if refine:
        sig = res.signal.to_numpy()
        inc = res.incident_id.to_numpy() if "incident_id" in res else np.array([None] * len(res))
        rows = list(res.itertuples(index=False))
        # bridge single-day gaps
        for i in range(1, len(res) - 1):
            if (not flag[i] and flag[i - 1] and flag[i + 1] and mer[i - 1] == mer[i] == mer[i + 1]
                    and fam[i - 1] == fam[i + 1] and _deviates(fam[i - 1], sig[i - 1], rows[i])):
                flag[i], reason[i] = True, "bridge"
        # onset refinement (backwards from each episode start)
        for i in range(len(res)):
            # network incidents are excluded: the scan statistic already localises their onset exactly
            if flag[i] and (i == 0 or not flag[i - 1] or mer[i - 1] != mer[i]) and not isinstance(inc[i], str):
                j, steps = i - 1, 0
                while j >= 0 and steps < ONSET_MAX_DAYS and mer[j] == mer[i] and not flag[j] \
                        and _deviates(fam[i], sig[i], rows[j]):
                    flag[j], reason[j] = True, "onset"
                    j -= 1
                    steps += 1
    res["is_anomaly"] = flag.astype(int)
    res["flag_reason"] = reason
    # episodes
    ep, eid = [], 0
    prev_m, prev_f = None, 0
    for m, f in zip(mer, flag):
        if f and not (prev_f and prev_m == m):
            eid += 1
        ep.append(f"EP-{eid:04d}" if f else None)
        prev_m, prev_f = m, f
    res["episode_id"] = ep
    res["criticality"] = None
    for lo, lvl in sorted(config.CRITICALITY_BANDS, reverse=True):
        mask = res.is_anomaly.eq(1) & res.criticality.isna() & (res.anomaly_score >= lo)
        res.loc[mask, "criticality"] = lvl
    res.loc[res.is_anomaly.eq(1) & res.criticality.isna(), "criticality"] = "Medium"
    return res
