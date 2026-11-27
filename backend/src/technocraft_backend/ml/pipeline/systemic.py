"""Cross-merchant (systemic) incident detection — feeds both the detector and E4.

A gateway, acquirer or channel outage shows up as the *same* deviation in many
merchants at the same time. Looking at the network level first gives far more
statistical power than any single merchant has, and lets us attribute a
merchant's anomaly to a shared root cause.

Detectors
* channel x day rejection rate     (beta-binomial vs the channel's own history)
  -> localised in time with an exact scan over all [h1, h2] hour windows
* channel x day activity volume    (negative-binomial vs trailing weekday-adjusted median)
* category x day activity volume   (non-holiday days; holidays are calendar effects)
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from .. import config
from .detector import _betabin_sf, _ev

NET_KAPPA = 400.0       # network rates are far more stable than single-merchant rates
NET_EVIDENCE_MIN = 8.0  # -log10 p required to open a systemic incident
MEMBER_MIN_DECLINES = 2


def _scan_window(dec_h: np.ndarray, n_h: np.ndarray, p0: float):
    """Most likely contiguous window of elevated rejection (Kulldorff-style LLR scan)."""
    best = (0.0, 0, 23)
    for a in range(24):
        for b in range(a, 24):
            k, n = dec_h[a:b + 1].sum(), n_h[a:b + 1].sum()
            if n == 0 or k / n <= p0:
                continue
            p = k / n
            llr = k * math.log(p / p0) + (n - k) * math.log(max(1 - p, 1e-9) / (1 - p0))
            if llr > best[0]:
                best = (llr, a, b)
    return best


def detect_systemic(tx: pd.DataFrame, res: pd.DataFrame) -> tuple[list[dict], pd.DataFrame]:
    tx = tx.copy()
    tx["is_dec"] = tx.transaction_status.eq("Declined")
    train = tx[tx.split == "train"]
    ch_rate = (train.groupby("payment_channel").is_dec.sum() + 5) / (train.groupby("payment_channel").size() + 100)
    incidents: list[dict] = []
    member_rows = []

    # ---------------- rejection incidents per channel-day
    g = tx.groupby(["date", "payment_channel"]).agg(n=("is_dec", "size"), k=("is_dec", "sum")).reset_index()
    for r in g.itertuples(index=False):
        p0 = float(ch_rate.get(r.payment_channel, 0.03))
        e_net = _ev(_betabin_sf(int(r.k), int(r.n), p0, NET_KAPPA))
        if e_net < NET_EVIDENCE_MIN:
            continue
        sub = tx[(tx.date == r.date) & (tx.payment_channel == r.payment_channel)]
        dec_h = sub.groupby("hour").is_dec.sum().reindex(range(24), fill_value=0).to_numpy()
        n_h = sub.groupby("hour").size().reindex(range(24), fill_value=0).to_numpy()
        llr, h1, h2 = _scan_window(dec_h, n_h, p0)
        win = sub[(sub.hour >= h1) & (sub.hour <= h2)]
        rate_in = float(win.is_dec.mean()) if len(win) else 0.0
        outside = sub[(sub.hour < h1) | (sub.hour > h2)]
        rate_out = float(outside.is_dec.mean()) if len(outside) else 0.0
        mem = win.groupby("merchant_id").agg(m=("is_dec", "size"), k=("is_dec", "sum")).reset_index()
        members = []
        for mr in mem.itertuples(index=False):
            e_m = _ev(_betabin_sf(int(mr.k), int(mr.m), p0, config.BETABIN_CONCENTRATION))
            members.append(dict(merchant_id=mr.merchant_id, tx_in_window=int(mr.m), declined_in_window=int(mr.k),
                                member_evidence=round(e_m, 2),
                                impacted=bool(mr.k >= MEMBER_MIN_DECLINES or (mr.k >= 1 and mr.k == mr.m))))
        n_imp = sum(m["impacted"] for m in members)
        if n_imp < 3:
            continue
        iid = f"SYS-{pd.Timestamp(r.date):%Y%m%d}-{_slug(r.payment_channel)}-DEC"
        incidents.append(dict(
            incident_id=iid, kind="CHANNEL_REJECTIONS", date=pd.Timestamp(r.date).strftime("%Y-%m-%d"),
            channel=r.payment_channel, category=None, hour_start=int(h1), hour_end=int(h2),
            network_evidence=round(e_net, 2), scan_llr=round(llr, 2),
            tx_in_window=int(len(win)), declined_in_window=int(win.is_dec.sum()),
            rate_in_window=round(rate_in, 4), rate_outside_window=round(rate_out, 4), baseline_rate=round(p0, 4),
            merchants_impacted=n_imp, merchants_with_traffic=len(members),
            members=sorted(members, key=lambda x: -x["declined_in_window"]),
            root_cause_hypothesis=(f"Rejections concentrated on the {r.payment_channel} channel between "
                                   f"{h1:02d}:00 and {h2:02d}:59 across {n_imp} merchants of different categories "
                                   f"-> most likely a shared gateway / authorisation-side issue, not merchant-side."),
            hourly=dict(declined=dec_h.tolist(), total=n_h.tolist()),
        ))
        for m in members:
            member_rows.append(dict(merchant_id=m["merchant_id"], date=pd.Timestamp(r.date), incident_id=iid,
                                    member_evidence=m["member_evidence"], impacted=m["impacted"],
                                    declined_in_window=m["declined_in_window"], tx_in_window=m["tx_in_window"]))

    # ---------------- volume incidents per channel-day and category-day (non-holiday)
    for dim, kind in (("payment_channel", "CHANNEL_VOLUME_DROP"), ("merchant_category", "CATEGORY_VOLUME_DROP")):
        cnt = tx.groupby(["date", dim]).size().unstack(fill_value=0).sort_index()
        dow = cnt.index.dayofweek
        for col in cnt.columns:
            s = cnt[col].astype(float)
            dowm = s.groupby(dow).transform("median")
            norm = s / dowm.replace(0, np.nan) * s.median()
            for i in range(28, len(s)):
                day = s.index[i]
                if config.HOLIDAYS.get(day.strftime("%Y-%m-%d")):
                    continue
                ref = norm.iloc[i - 28:i]
                f = dowm.iloc[i] / s.median() if s.median() else 1
                mu = float(ref.median() * f)
                if mu < 20 or s.iloc[i] >= 0.6 * mu:
                    continue
                e = _ev(stats.poisson.cdf(s.iloc[i], mu))
                if e < NET_EVIDENCE_MIN:
                    continue
                incidents.append(dict(
                    incident_id=f"SYS-{day:%Y%m%d}-{_slug(col)}-VOL", kind=kind, date=day.strftime("%Y-%m-%d"),
                    channel=col if dim == "payment_channel" else None,
                    category=col if dim == "merchant_category" else None,
                    hour_start=0, hour_end=23, network_evidence=round(e, 2), observed=int(s.iloc[i]),
                    expected=round(mu, 1), members=[], merchants_impacted=0,
                    root_cause_hypothesis=f"{col} activity at {s.iloc[i] / mu:.0%} of its usual level on a non-holiday day."))
    members_df = pd.DataFrame(member_rows, columns=["merchant_id", "date", "incident_id", "member_evidence", "impacted",
                                                    "declined_in_window", "tx_in_window"])
    return incidents, members_df


def _slug(s: str) -> str:
    return "".join(ch for ch in s.upper() if ch.isalnum())[:10]
