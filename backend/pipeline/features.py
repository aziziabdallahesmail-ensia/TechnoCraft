"""Merchant-day and merchant-hour aggregate features."""

import pandas as pd


def merchant_day(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"merchant_id", "transaction_date", "amount"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"Missing transaction columns: {', '.join(sorted(missing))}")

    work = frame.assign(date=frame["transaction_date"].dt.date)
    return (
        work.groupby(["merchant_id", "date"], as_index=False)
        .agg(
            transaction_count=("amount", "size"),
            amount_sum=("amount", "sum"),
            amount_median=("amount", "median"),
            amount_std=("amount", "std"),
        )
    )


def merchant_hour(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"merchant_id", "transaction_date", "amount"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"Missing transaction columns: {', '.join(sorted(missing))}")

    work = frame.assign(
        date=frame["transaction_date"].dt.date,
        hour=frame["transaction_date"].dt.hour,
    )
    return (
        work.groupby(["merchant_id", "date", "hour"], as_index=False)
        .agg(
            transaction_count=("amount", "size"),
            amount_sum=("amount", "sum"),
        )
    )
