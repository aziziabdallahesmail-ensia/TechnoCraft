"""Input cleaning with an auditable summary."""

import pandas as pd


def clean(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    cleaned = frame.copy()
    before = len(cleaned)
    cleaned.columns = [column.strip() for column in cleaned.columns]

    if "transaction_date" in cleaned.columns:
        cleaned["transaction_date"] = pd.to_datetime(
            cleaned["transaction_date"], errors="coerce"
        )
    if "amount" in cleaned.columns:
        cleaned["amount"] = pd.to_numeric(cleaned["amount"], errors="coerce")

    cleaned = cleaned.dropna(subset=[
        column for column in ("merchant_id", "transaction_date")
        if column in cleaned.columns
    ])
    report = {
        "rows_in": before,
        "rows_out": len(cleaned),
        "rows_dropped": before - len(cleaned),
    }
    return cleaned, report
