"""Merchant-day aggregation (unit of analysis = merchant x calendar day).

A merchant's timeline starts at its first observed transaction (onboarding)
and runs until the last date of the dataset; days with no transaction inside
that span are explicit zero rows (this is what makes interruptions visible).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import config

CHANNELS = ["E-commerce (CIB / Edahabia)", "TPE / POS Terminal", "Mobile App",
            "Contactless / NFC", "Bank Transfer / Virement", "Unknown"]


def _longest_zero_run(hours: np.ndarray) -> int:
    best = cur = 0
    for v in hours:
        cur = cur + 1 if v == 0 else 0
        best = max(best, cur)
    return best


def daily_table(tx: pd.DataFrame, *, end_date=None) -> pd.DataFrame:
    tx = tx.copy()
    tx["is_acc"] = tx.transaction_status.eq("Accepted")
    tx["is_dec"] = tx.transaction_status.eq("Declined")
    tx["is_can"] = tx.transaction_status.eq("Cancelled")
    tx["is_ref"] = tx.transaction_status.eq("Refunded")
    tx["amt_acc"] = np.where(tx.is_acc & tx.amount_valid, tx.amount, 0.0)
    tx["amt_ok"] = np.where(tx.amount_valid, tx.amount, np.nan)
    tx["amt_dec"] = np.where(tx.is_dec & tx.amount_valid, tx.amount, 0.0)
    tx["amt_can"] = np.where(tx.is_can & tx.amount_valid, tx.amount, 0.0)

    g = tx.groupby(["merchant_id", "date"])
    d = pd.DataFrame({
        "n_tx": g.size(),
        "n_acc": g.is_acc.sum(),
        "n_dec": g.is_dec.sum(),
        "n_can": g.is_can.sum(),
        "n_ref": g.is_ref.sum(),
        "amt_acc": g.amt_acc.sum(),
        "amt_max": g.amt_acc.max(),
        "amt_dec": g.amt_dec.sum(),
        "amt_can": g.amt_can.sum(),
        "ticket_median": g.amt_ok.median(),
        "n_cards": g.card_token.nunique(),
    })
    # value without the single largest accepted payment: a lone outlier must not
    # be able to create an "amount spike" by itself.
    d["amt_trim"] = d.amt_acc - d.amt_max

    # hourly profile
    hourly = tx.groupby(["merchant_id", "date", "hour"]).size().unstack(fill_value=0).reindex(
        columns=range(24), fill_value=0)
    d["active_hours"] = (hourly > 0).sum(axis=1)
    d["max_gap_h"] = [_longest_zero_run(r) for r in hourly.values]
    # channel mix
    ch = tx.groupby(["merchant_id", "date", "payment_channel"]).size().unstack(fill_value=0)
    ch = ch.reindex(columns=CHANNELS, fill_value=0)
    ch.columns = [f"ch_{i}" for i in range(len(CHANNELS))]
    chd = tx[tx.is_dec].groupby(["merchant_id", "date", "payment_channel"]).size().unstack(fill_value=0)
    chd = chd.reindex(columns=CHANNELS, fill_value=0)
    chd.columns = [f"chdec_{i}" for i in range(len(CHANNELS))]
    d = d.join(ch).join(chd)

    # complete grid: from merchant onboarding to the global last date
    last = tx.date.max() if end_date is None else pd.Timestamp(end_date).normalize()
    if last < tx.date.max():
        raise ValueError("Calendar end precedes an input transaction")
    first = tx.groupby("merchant_id").date.min()
    cat = tx.groupby("merchant_id").merchant_category.agg(lambda s: s.mode().iat[0])
    split_bounds = tx.groupby("split").date.agg(["min", "max"])
    rows = []
    for m, f in first.items():
        for day in pd.date_range(f, last, freq="D"):
            rows.append((m, day))
    grid = pd.MultiIndex.from_tuples(rows, names=["merchant_id", "date"])
    d = d.reindex(grid)
    count_cols = [c for c in d.columns if c not in ("ticket_median",)]
    d[count_cols] = d[count_cols].fillna(0)
    d["max_gap_h"] = np.where(d.n_tx == 0, 24, d.max_gap_h)
    d = d.reset_index()
    d["merchant_category"] = d.merchant_id.map(cat)
    d["onboard_date"] = d.merchant_id.map(first)
    d["age_days"] = (d.date - d.onboard_date).dt.days
    d["dow"] = d.date.dt.dayofweek
    d["is_weekend"] = d.dow.isin(config.WEEKEND_DOW)
    d["date_str"] = d.date.dt.strftime("%Y-%m-%d")
    d["holiday"] = d.date_str.map(config.HOLIDAYS)
    d["split"] = np.where(d.date <= split_bounds.loc["train", "max"], "train", "test")
    for c in ["n_tx", "n_acc", "n_dec", "n_can", "n_ref", "n_cards", "active_hours", "max_gap_h"]:
        d[c] = d[c].astype(int)
    return d.sort_values(["merchant_id", "date"]).reset_index(drop=True)


def hourly_matrix(tx: pd.DataFrame) -> pd.DataFrame:
    """(merchant, date) x 24 hours count matrix, used by explanations."""
    return tx.groupby(["merchant_id", "date", "hour"]).size().unstack(fill_value=0).reindex(
        columns=range(24), fill_value=0)
