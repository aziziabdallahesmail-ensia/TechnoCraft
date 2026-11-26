import pandas as pd

from backend.pipeline.cleaning import clean
from backend.pipeline.ingest import load_transactions


def test_ingestion_drops_masked_pan(tmp_path):
    source = tmp_path / "transactions.csv"
    source.write_text(
        "merchant_id,masked_pan,transaction_date,amount\n"
        "m1,secret,2024-01-01,10\n",
        encoding="utf-8",
    )

    transactions = load_transactions(source)

    assert "masked_pan" not in transactions.columns
    assert transactions.loc[0, "merchant_id"] == "m1"


def test_clean_parses_dates_and_reports_dropped_rows():
    source = pd.DataFrame({
        "merchant_id": ["m1", None],
        "transaction_date": ["2024-01-01", "2024-01-02"],
        "amount": ["12.5", "9"],
    })

    cleaned, report = clean(source)

    assert len(cleaned) == 1
    assert pd.api.types.is_datetime64_any_dtype(cleaned["transaction_date"])
    assert report == {"rows_in": 2, "rows_out": 1, "rows_dropped": 1}
