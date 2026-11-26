"""Per-merchant reference summaries."""

import pandas as pd


def merchant_baseline(daily: pd.DataFrame) -> pd.DataFrame:
    required = {"merchant_id", "transaction_count"}
    missing = required.difference(daily.columns)
    if missing:
        raise ValueError(f"Missing feature columns: {', '.join(sorted(missing))}")

    return (
        daily.groupby("merchant_id", as_index=False)
        .agg(
            normal_count_median=("transaction_count", "median"),
            normal_count_mad=(
                "transaction_count",
                lambda values: (values - values.median()).abs().median(),
            ),
        )
    )
