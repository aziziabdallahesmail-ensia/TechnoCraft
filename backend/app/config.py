"""Shared paths and detection defaults."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
DATABASE_PATH = PROCESSED_DIR / "satim.duckdb"

ANOMALY_THRESHOLD = 0.8
BASELINE_WINDOW_DAYS = 28
FORECAST_HORIZON_DAYS = 7
