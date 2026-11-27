"""Data loading & cleaning.

Policy (see docs/DECISION_LOG.md, D-002):
* exact duplicate rows                -> removed (same card, same second, same amount = double ingestion)
* unparsable timestamps / merchant id -> removed
* missing amount                      -> row KEPT (it is still a transaction attempt: counts, statuses)
                                         but excluded from value metrics (amount_valid = False)
* negative amount                     -> sign error: absolute value used, flagged `amount_sign_fixed`
* zero amount                         -> kept, excluded from ticket statistics
* missing payment_channel             -> "Unknown" (kept: dropping would bias volume)
* missing merchant_category           -> imputed from the merchant's own (single) category
* masked_pan                          -> NEVER leaves this module: replaced by a salted
                                         pseudonymous card token + coarse issuer group
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .. import config

VALID_STATUSES = {"Accepted", "Declined", "Cancelled", "Refunded"}
_SALT = "satim-technocraft-2026"


@dataclass
class CleaningReport:
    source: str
    rows_raw: int = 0
    rows_clean: int = 0
    steps: list = field(default_factory=list)

    def add(self, step: str, rows: int, action: str, why: str):
        self.steps.append({"step": step, "rows_affected": int(rows), "action": action, "why": why})

    def to_dict(self):
        return {"source": self.source, "rows_raw": self.rows_raw, "rows_clean": self.rows_clean, "steps": self.steps}


def _card_token(pan: str) -> str:
    return "C-" + hashlib.sha256((_SALT + str(pan)).encode()).hexdigest()[:10]


def clean_transactions(df: pd.DataFrame, source: str, *, source_ids=None) -> tuple[pd.DataFrame, CleaningReport]:
    rep = CleaningReport(source=source, rows_raw=len(df))
    df = df.copy()

    dups = df.duplicated()
    rep.add("exact_duplicates", dups.sum(), "removed",
            "Identical card, timestamp, amount, channel and status: double ingestion of one payment.")
    df = df[~dups]
    # Optional transport metadata is attached AFTER the original duplicate decision.
    if source_ids is not None:
        df = df.copy()
        df["source_id"] = pd.Series(source_ids, index=dups.index).loc[df.index]

    df["ts"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    bad = df["ts"].isna() | ~df["merchant_id"].astype(str).str.match(r"^MER-\d+$")
    rep.add("invalid_timestamp_or_merchant", bad.sum(), "removed", "Cannot be placed on a merchant timeline.")
    df = df[~bad]

    df["transaction_status"] = df["transaction_status"].astype(str).str.strip().str.title()
    bad_status = ~df["transaction_status"].isin(VALID_STATUSES)
    rep.add("unknown_status", bad_status.sum(), "removed", "Status outside the 4 known values.")
    df = df[~bad_status]

    miss_amt = df["amount"].isna()
    rep.add("missing_amount", miss_amt.sum(), "kept for counts, excluded from value metrics",
            "The attempt happened (it affects activity and rejection rate) but its value is unknown.")
    neg = df["amount"] < 0
    rep.add("negative_amount", neg.sum(), "absolute value used, flagged",
            "Negative values appear on Accepted payments with normal magnitudes: a sign error, not a refund "
            "(refunds have their own status and positive amounts).")
    df["amount_sign_fixed"] = neg
    df["amount"] = df["amount"].abs()
    zero = df["amount"] == 0
    rep.add("zero_amount", zero.sum(), "kept, excluded from ticket statistics", "Zero-value authorisation checks.")
    df["amount_valid"] = df["amount"].notna() & (df["amount"] > 0)

    miss_ch = df["payment_channel"].isna()
    rep.add("missing_channel", miss_ch.sum(), "set to 'Unknown'", "Dropping them would under-count activity.")
    df["payment_channel"] = df["payment_channel"].fillna("Unknown")

    miss_cat = df["merchant_category"].isna()
    mode_cat = (df.dropna(subset=["merchant_category"]).groupby("merchant_id")["merchant_category"]
                .agg(lambda s: s.mode().iat[0]))
    df["merchant_category"] = df["merchant_category"].fillna(df["merchant_id"].map(mode_cat)).fillna("Unknown")
    rep.add("missing_category", miss_cat.sum(), "imputed from merchant's own category",
            "Each merchant has exactly one category in the data, so imputation is lossless.")

    # Privacy: masked_pan is replaced and dropped.
    df["card_token"] = df["masked_pan"].map(_card_token)
    df["issuer_group"] = df["masked_pan"].astype(str).str[:4]
    df = df.drop(columns=["masked_pan", "transaction_date"])
    rep.add("masked_pan", len(df), "pseudonymised (salted hash) and dropped",
            "Card numbers must never reach the interface (spec §4 privacy rule).")

    df["date"] = df["ts"].dt.normalize()
    df["hour"] = df["ts"].dt.hour.astype(int)
    df = df.sort_values(["ts", "merchant_id"]).reset_index(drop=True)
    df["tx_id"] = (source[:2].upper() + "-" + df.index.astype(str).str.zfill(6))
    rep.rows_clean = len(df)
    return df, rep


def load_all():
    """Returns (transactions, labels, template, reports). Transactions of train and
    test are concatenated into one continuous timeline (test days use train history)."""
    tr_raw = pd.read_csv(config.TRAIN_X)
    te_raw = pd.read_csv(config.TEST_X)
    tr, r1 = clean_transactions(tr_raw, "train")
    te, r2 = clean_transactions(te_raw, "test")
    tr["split"] = "train"
    te["split"] = "test"
    tx = pd.concat([tr, te], ignore_index=True)
    labels = pd.read_csv(config.TRAIN_Y, parse_dates=["date"])
    template = pd.read_csv(config.TEMPLATE, parse_dates=["date"])
    return tx, labels, template, [r1.to_dict(), r2.to_dict()]
