"""Build cleaned feature tables and persist them to DuckDB and Parquet."""

import duckdb

from backend.app.config import DATABASE_PATH, PROCESSED_DIR, RAW_DIR
from backend.pipeline.baseline import merchant_baseline
from backend.pipeline.cleaning import clean
from backend.pipeline.features import merchant_day, merchant_hour
from backend.pipeline.ingest import load_labels, load_transactions


def run() -> None:
    transaction_path = RAW_DIR / "X_train_transactions.csv"
    label_path = RAW_DIR / "y_train_labels.csv"
    missing = [path for path in (transaction_path, label_path) if not path.is_file()]
    if missing:
        paths = ", ".join(str(path) for path in missing)
        raise FileNotFoundError(f"Required source CSV(s) not found: {paths}")

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    transactions, cleaning_report = clean(load_transactions(transaction_path))
    labels = load_labels(label_path)
    daily = merchant_day(transactions)
    hourly = merchant_hour(transactions)
    baseline = merchant_baseline(daily)

    daily.to_parquet(PROCESSED_DIR / "merchant_day.parquet", index=False)
    hourly.to_parquet(PROCESSED_DIR / "merchant_hour.parquet", index=False)
    baseline.to_parquet(PROCESSED_DIR / "merchant_baseline.parquet", index=False)

    with duckdb.connect(str(DATABASE_PATH)) as connection:
        connection.register("transactions_frame", transactions)
        connection.register("labels_frame", labels)
        connection.register("merchant_day_frame", daily)
        connection.register("merchant_hour_frame", hourly)
        connection.register("merchant_baseline_frame", baseline)
        for table, frame_name in (
            ("transactions", "transactions_frame"),
            ("labels", "labels_frame"),
            ("merchant_day", "merchant_day_frame"),
            ("merchant_hour", "merchant_hour_frame"),
            ("merchant_baseline", "merchant_baseline_frame"),
        ):
            connection.execute(
                f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM {frame_name}"
            )

    print(
        "Pipeline complete: "
        f"{cleaning_report['rows_out']} transactions retained; "
        f"{cleaning_report['rows_dropped']} rows dropped."
    )


if __name__ == "__main__":
    run()
