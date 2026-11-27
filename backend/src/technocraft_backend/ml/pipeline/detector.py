"""Statistical evidence engine.

For every merchant-day we compute an *expected* value for each indicator from
the merchant's own recent normal history (robust, contamination-gated, weekday
and holiday aware) and turn each deviation into an evidence score
e = -log10(p-value) under an explicit probabilistic model:

  activity count   ~ Negative-Binomial(mu, alpha)          -> drop / surge / interruption
  rejection count  ~ Beta-Binomial(n, p0, kappa)           -> rejection spike
  cancel / refund  ~ Beta-Binomial(n, p0, kappa)
  accepted value   ~ log-normal around expected            -> value surge (ticket-driven)
  channel mix      ~ G-test vs reference mix               -> channel shift
  7-day level      ~ log-normal vs long-term profile       -> gradual drift

The engine is processed day by day ("online"), so the baseline used on a day
only contains information available up to the previous day, and days already
judged anomalous are excluded from future baselines (no contamination).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from .. import config
from .features import CHANNELS

EV_COLS = ["e_drop", "e_surge", "e_amount", "e_dec", "e_can", "e_ref", "e_channel", "e_drift"]
_NCH = len(CHANNELS)


def _ev(p: float) -> float:
    p = max(float(p), 1e-300)
    return float(min(-math.log10(p), config.EVIDENCE_CAP))


def _robust_normal_days(daily: pd.DataFrame) -> pd.DataFrame:
    """LABEL-FREE selection of ordinary days for estimating seasonality and dispersion:
    training period, no public holiday, and activity within 3 robust SDs (MAD) of the
    merchant's own median (log scale). No y_train label is used anywhere in the engine."""
    d = daily[(daily.split == "train") & daily.holiday.isna()].copy()
    lg = np.log1p(d.n_tx)
    med = lg.groupby(d.merchant_id).transform("median")
    mad = (lg - med).abs().groupby(d.merchant_id).transform("median").clip(lower=0.1) * 1.4826
    return d[(lg - med).abs() <= 3 * mad]


def dow_factors(daily: pd.DataFrame, labels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Weekday multipliers per category, shrunk towards the network-wide profile (label-free)."""
    d = _robust_normal_days(daily)
    d = d.assign(rel=d.n_tx / d.groupby("merchant_id").n_tx.transform("mean"))
    glob = d.groupby("dow").rel.mean()
    glob = glob / glob.mean()
    out = {}
    k = 20.0
    for cat, g in d.groupby("merchant_category"):
        c = g.groupby("dow").rel.agg(["mean", "size"])
        f = (c["mean"] * c["size"] + glob * k) / (c["size"] + k)
        out[cat] = f / f.mean()
    res = pd.DataFrame(out).T
    res.loc["__global__"] = glob
    return res


def estimate_dispersion(daily: pd.DataFrame, labels: pd.DataFrame | None = None) -> float:
    """Negative-binomial over-dispersion alpha: Var = mu + alpha * mu^2 (method of moments, label-free)."""
    d = _robust_normal_days(daily)
    s = d.groupby("merchant_id").n_tx.agg(["mean", "var"])
    alpha = ((s["var"] - s["mean"]) / s["mean"] ** 2).clip(lower=0.005).median()
    return float(alpha)


def _nb(mu: float, alpha: float):
    n = 1.0 / alpha
    return stats.nbinom(n, n / (n + max(mu, 1e-6)))


def _betabin_sf(k: int, n: int, p0: float, kappa: float) -> float:
    if n <= 0 or k <= 0:
        return 1.0
    a, b = p0 * kappa, (1 - p0) * kappa
    return float(stats.betabinom.sf(k - 1, n, a, b))


def _robust_sd(x: np.ndarray) -> float:
    if len(x) < 3:
        return config.LOG_SD_FLOOR * 2
    mad = np.median(np.abs(x - np.median(x))) * 1.4826
    return max(float(mad), config.LOG_SD_FLOOR)


def run_engine(daily: pd.DataFrame, labels: pd.DataFrame, holiday_adjust: bool = True, gate: bool = True,
               channel_dec: bool = True) -> pd.DataFrame:
    """Adds expected values, evidence columns and a `gate_normal` flag to `daily`."""
    daily = daily.sort_values(["date", "merchant_id"]).reset_index(drop=True)
    dowf = dow_factors(daily, labels)
    alpha = estimate_dispersion(daily, labels)
    glob_rates = {
        "dec": daily.n_dec.sum() / daily.n_tx.sum(),
        "can": daily.n_can.sum() / daily.n_tx.sum(),
        "ref": daily.n_ref.sum() / daily.n_tx.sum(),
    }
    ch_cols = [f"ch_{i}" for i in range(_NCH)]

    # per-merchant history of *normal* days (dicts of lists)
    hist: dict[str, dict[str, list]] = {}
    out_rows = []
    dates = sorted(daily.date.unique())
    first_date = dates[0]
    merchant_first = daily.groupby("merchant_id").date.min()
    cat_map = daily.groupby("merchant_id").merchant_category.first().to_dict()

    def factor(cat, dow):
        tbl = dowf.loc[cat] if cat in dowf.index else dowf.loc["__global__"]
        return float(tbl[dow])

    for day in dates:
        today = daily[daily.date == day]
        staged = []
        for r in today.itertuples(index=False):
            h = hist.setdefault(r.merchant_id, {k: [] for k in
                                ["date", "n_norm", "amt_norm", "ticket", "n", "dec", "can", "ref", "ch", "chdec", "all_n_norm"]})
            f = factor(r.merchant_category, r.dow)
            ref_n = np.array(h["n_norm"][-config.BASELINE_WINDOW_DAYS:])
            ref_a = np.array(h["amt_norm"][-config.BASELINE_WINDOW_DAYS:])
            ref_t = np.array(h["ticket"][-config.BASELINE_WINDOW_DAYS:])
            ref_t = ref_t[~np.isnan(ref_t)] if len(ref_t) else ref_t
            n_hist = len(ref_n)
            original = merchant_first[r.merchant_id] == first_date
            mode = "own_history"
            if n_hist >= config.BASELINE_MIN_DAYS:
                lvl_n, lvl_a = np.median(ref_n), np.median(ref_a)
                sd_a = _robust_sd(np.log1p(ref_a) - np.log1p(lvl_a))
                lvl_t = np.median(ref_t) if len(ref_t) else np.nan
                sd_t = _robust_sd(np.log(ref_t) - np.log(lvl_t)) if len(ref_t) >= 3 else 0.5
            elif original:
                mode = "warm_up"  # dataset start: use the merchant's first 14 days (documented, D-004)
                w = daily[(daily.merchant_id == r.merchant_id) & (daily.date < first_date + pd.Timedelta(days=14))]
                fw = np.array([factor(r.merchant_category, x) for x in w.dow])
                lvl_n = float(np.median(w.n_tx / fw))
                lvl_a = float(np.median(w.amt_acc / fw))
                sd_a = _robust_sd(np.log1p(w.amt_acc / fw) - np.log1p(lvl_a))
                tk = (w.amt_trim / (w.n_acc - 1).clip(lower=1)).values
                tk = tk[tk > 0]
                lvl_t = float(np.median(tk)) if len(tk) else np.nan
                sd_t = _robust_sd(np.log(tk) - np.log(lvl_t)) if len(tk) >= 3 else 0.5
            else:
                mode = "cold_start"  # new merchant: shrink own (short) history towards category peers
                peers = [hist[m] for m in hist if m != r.merchant_id and len(hist[m]["n_norm"]) >= 7
                         and cat_map.get(m) == r.merchant_category]
                if not peers:
                    peers = [hist[m] for m in hist if m != r.merchant_id and len(hist[m]["n_norm"]) >= 7]
                p_n = float(np.median([np.median(p["n_norm"][-28:]) for p in peers]))
                p_a = float(np.median([np.median(p["amt_norm"][-28:]) for p in peers]))
                k0 = config.COLD_START_PSEUDO_DAYS
                lvl_n = (ref_n.sum() + k0 * p_n) / (n_hist + k0)
                lvl_a = (ref_a.sum() + k0 * p_a) / (n_hist + k0)
                sd_a, lvl_t, sd_t = 0.6, np.nan, 0.6

            staged.append(dict(row=r, f=f, lvl_n=lvl_n, lvl_a=lvl_a, sd_a=sd_a, lvl_t=lvl_t, sd_t=sd_t,
                               mode=mode, n_hist=n_hist))

        # ---- holiday factor: measured on peers the same day (leave-one-out, per category)
        hol = today.holiday.iloc[0] if len(today) else None
        if isinstance(hol, str) and holiday_adjust:
            ratios = pd.DataFrame([(s["row"].merchant_id, s["row"].merchant_category,
                                    s["row"].n_tx / max(s["lvl_n"] * s["f"], 0.5)) for s in staged],
                                  columns=["m", "cat", "ratio"])
            for s in staged:
                peer = ratios[(ratios.cat == s["row"].merchant_category) & (ratios.m != s["row"].merchant_id)]
                if len(peer) < 3:
                    peer = ratios[ratios.m != s["row"].merchant_id]
                s["hol_f"] = float(np.clip(peer.ratio.median(), 0.03, 1.5))
        else:
            for s in staged:
                s["hol_f"] = 1.0

        # ---- evidence
        for s in staged:
            r = s["row"]
            h = hist[r.merchant_id]
            mu_n = max(s["lvl_n"] * s["f"] * s["hol_f"], 0.3)
            mu_a = max(s["lvl_a"] * s["f"] * s["hol_f"], 1.0)
            nb = _nb(mu_n, alpha)
            e_drop = _ev(nb.cdf(r.n_tx)) if r.n_tx < mu_n else 0.0
            e_surge = _ev(nb.sf(r.n_tx - 1)) if r.n_tx > mu_n else 0.0

            # value: ticket-driven surge (both total value and trimmed ticket must be high)
            z_amt = (math.log1p(r.amt_acc) - math.log1p(mu_a)) / s["sd_a"]
            ticket = r.amt_trim / max(r.n_acc - 1, 1) if r.n_acc >= 2 else np.nan
            if not np.isnan(s["lvl_t"]) and not np.isnan(ticket) and ticket > 0:
                z_t = (math.log(ticket) - math.log(s["lvl_t"])) / s["sd_t"]
            else:
                z_t = 0.0
            e_amount = _ev(stats.norm.sf(min(z_amt, z_t))) if min(z_amt, z_t) > 0 else 0.0

            # rates (beta-binomial with merchant-specific smoothed baseline)
            n_ref_days = sum(h["n"][-28:])
            def rate(key, glob):
                k = config.RATE_PRIOR_STRENGTH
                return (sum(h[key][-28:]) + k * glob) / (n_ref_days + k)
            p_dec, p_can, p_ref = rate("dec", glob_rates["dec"]), rate("can", glob_rates["can"]), rate("ref", glob_rates["ref"])
            kap = config.BETABIN_CONCENTRATION
            e_dec_day = _ev(_betabin_sf(r.n_dec, r.n_tx, p_dec, kap))
            # rejections concentrated in one channel (gateway / acquirer-side incidents):
            # channel-level test, Bonferroni-penalised for the number of channels tested.
            e_dec_ch, dec_ch = 0.0, None
            obs_ch = np.array([getattr(r, c) for c in ch_cols], dtype=float)
            dec_obs = np.array([getattr(r, f"chdec_{i}") for i in range(_NCH)], dtype=float)
            ref_ch_n = np.sum(h["ch"][-28:], axis=0) if h["ch"] else np.zeros(_NCH)
            ref_ch_d = np.sum(h["chdec"][-28:], axis=0) if h["chdec"] else np.zeros(_NCH)
            for i in (range(_NCH) if channel_dec else []):
                if obs_ch[i] >= 2 and dec_obs[i] >= 2:
                    k = config.RATE_PRIOR_STRENGTH
                    p_c = (ref_ch_d[i] + k * p_dec) / (ref_ch_n[i] + k)
                    e_i = _ev(_betabin_sf(int(dec_obs[i]), int(obs_ch[i]), p_c, kap)) - math.log10(_NCH)
                    if e_i > e_dec_ch:
                        e_dec_ch, dec_ch = e_i, CHANNELS[i]
            e_dec = max(e_dec_day, e_dec_ch)
            e_can = _ev(_betabin_sf(r.n_can, r.n_tx, p_can, kap))
            e_ref = _ev(_betabin_sf(r.n_ref, r.n_tx, p_ref, kap))

            # channel mix: G-test vs smoothed reference mix
            e_channel = 0.0
            obs = np.array([getattr(r, c) for c in ch_cols], dtype=float)
            if h["ch"] and r.n_tx >= 5:
                refmix = np.sum(h["ch"][-28:], axis=0) + 1.0
                refmix = refmix / refmix.sum()
                exp = refmix * obs.sum()
                mask = obs > 0
                g = 2 * np.sum(obs[mask] * np.log(obs[mask] / exp[mask]))
                e_channel = _ev(stats.chi2.sf(g, _NCH - 1)) * 0.5  # down-weighted: weak signal alone

            # gradual drift: last-7-day level vs long-term profile (days 15..56 back)
            e_drift, drift_ratio = 0.0, np.nan
            alln = h["all_n_norm"]
            if len(alln) >= 35:
                today_norm = r.n_tx / s["f"] / s["hol_f"]
                recent = np.mean(alln[-6:] + [today_norm])
                older = np.median(alln[-56:-14])
                drift_ratio = recent / max(older, 0.5)
                # drift needs the CURRENT day to be low as well (otherwise the recovery
                # day after an outage would inherit the outage's zeros)
                if drift_ratio < 0.75 and today_norm < 0.75 * older and min(alln[-6:] + [today_norm]) > 0:
                    sd = _robust_sd(np.log1p(np.array(alln[-56:-14])) - np.log1p(older)) / math.sqrt(7) * 1.6
                    z = (math.log1p(older) - math.log1p(recent)) / sd
                    e_drift = _ev(stats.norm.sf(z)) * 0.8

            out_rows.append(dict(
                merchant_id=r.merchant_id, date=r.date, baseline_mode=s["mode"], baseline_days=s["n_hist"],
                dow_factor=round(s["f"], 4), holiday_factor=round(s["hol_f"], 4),
                exp_n_tx=mu_n, exp_amt_acc=mu_a, exp_ticket=s["lvl_t"], obs_ticket=ticket,
                exp_dec_rate=p_dec, exp_can_rate=p_can, exp_ref_rate=p_ref, drift_ratio=drift_ratio,
                e_drop=e_drop, e_surge=e_surge, e_amount=e_amount, e_dec=e_dec, e_can=e_can, e_ref=e_ref,
                e_channel=e_channel, e_drift=e_drift, e_dec_day=e_dec_day, dec_channel=dec_ch,
                z_amount=min(z_amt, z_t), z_amt_total=z_amt, z_ticket=z_t,
                level_n=s["lvl_n"], level_amt=s["lvl_a"], sd_amt=s["sd_a"], sd_ticket=s["sd_t"],
                ref_from=h["date"][-config.BASELINE_WINDOW_DAYS] if len(h["date"]) >= config.BASELINE_WINDOW_DAYS else (h["date"][0] if h["date"] else None),
                ref_to=h["date"][-1] if h["date"] else None,
            ))
            s["ev"] = max(e_drop, e_surge, e_amount, e_dec, e_can, e_ref)

        # ---- update histories; gate out abnormal days so they do not pollute the baseline
        for s in staged:
            r = s["row"]
            h = hist[r.merchant_id]
            h["all_n_norm"].append(r.n_tx / s["f"] / s["hol_f"])
            if (gate and s["ev"] >= 4.0) or isinstance(hol, str):
                continue
            h["date"].append(r.date)
            h["n_norm"].append(r.n_tx / s["f"])
            h["amt_norm"].append(r.amt_acc / s["f"])
            h["ticket"].append(r.amt_trim / max(r.n_acc - 1, 1) if r.n_acc >= 2 and r.amt_trim > 0 else np.nan)
            h["n"].append(r.n_tx)
            h["dec"].append(r.n_dec)
            h["can"].append(r.n_can)
            h["ref"].append(r.n_ref)
            h["ch"].append(np.array([getattr(r, c) for c in ch_cols], dtype=float))
            h["chdec"].append(np.array([getattr(r, f"chdec_{i}") for i in range(_NCH)], dtype=float))

    ev = pd.DataFrame(out_rows)
    res = daily.merge(ev, on=["merchant_id", "date"], how="left")
    res.attrs["alpha"] = alpha
    res.attrs["dow_factors"] = dowf
    return res.sort_values(["merchant_id", "date"]).reset_index(drop=True)




def multi_day_evidence(res: pd.DataFrame, alpha: float, windows=(2, 3, 4)) -> pd.DataFrame:
    """Pools evidence over short trailing windows so that a moderate deviation that
    persists for several days (e.g. activity at 45% of normal for 3 days) becomes
    detectable. The current day must deviate in the same direction (no bleeding
    into recovery days); a log10(k) penalty accounts for testing several windows."""
    res = res.sort_values(["merchant_id", "date"]).reset_index(drop=True)
    out = {c: np.zeros(len(res)) for c in ["w_drop", "w_surge", "w_dec", "w_amount"]}
    kap = config.BETABIN_CONCENTRATION
    for _, g in res.groupby("merchant_id", sort=False):
        idx = g.index.to_numpy()
        n, mu = g.n_tx.to_numpy(float), g.exp_n_tx.to_numpy(float)
        dec, pdec = g.n_dec.to_numpy(float), g.exp_dec_rate.to_numpy(float)
        z = g.z_amount.to_numpy(float)
        e1 = {"w_drop": g.e_drop.to_numpy(), "w_surge": g.e_surge.to_numpy(),
              "w_dec": g.e_dec_day.to_numpy(), "w_amount": g.e_amount.to_numpy()}
        low = n < 0.8 * mu
        high = n > 1.25 * mu
        decx = dec / np.maximum(n, 1) > 2 * pdec
        zp = z > 0.5
        for j in range(len(g)):
            best = dict(w_drop=0.0, w_surge=0.0, w_dec=0.0, w_amount=0.0)
            for k in windows:
                if j - k + 1 < 0:
                    continue
                sl = slice(j - k + 1, j + 1)
                pen = math.log10(len(windows))
                on, om = n[sl].sum(), mu[sl].sum()
                nb = _nb(om, alpha)
                # every day of the window must deviate in the same direction, and the
                # current day must carry some evidence of its own (p < 0.1)
                if low[sl].all() and e1["w_drop"][j] >= 1.0:
                    best["w_drop"] = max(best["w_drop"], _ev(nb.cdf(on)) - pen)
                if high[sl].all() and e1["w_surge"][j] >= 1.0:
                    best["w_surge"] = max(best["w_surge"], _ev(nb.sf(on - 1)) - pen)
                if decx[sl].all() and e1["w_dec"][j] >= 1.0:
                    p0 = float(np.average(pdec[sl], weights=np.maximum(n[sl], 1)))
                    best["w_dec"] = max(best["w_dec"], _ev(_betabin_sf(int(dec[sl].sum()), int(n[sl].sum()), p0, kap * k)) - pen)
                if zp[sl].all() and e1["w_amount"][j] >= 1.0:
                    best["w_amount"] = max(best["w_amount"], _ev(stats.norm.sf(z[sl].mean() * math.sqrt(k))) - pen)
            for c, v in best.items():
                out[c][idx[j]] = max(v, 0.0)
    for c, v in out.items():
        res[c] = v
    return res
