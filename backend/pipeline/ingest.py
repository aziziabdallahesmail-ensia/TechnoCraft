"""Read source CSVs while preventing card identifiers from entering derived data."""

from pathlib import Path

import pandas as pd


def load_transactions(path: Path) -> pd.DataFrame:
    """Load transactions and immediately discard any masked PAN column."""
    frame = pd.read_csv(path)
    pan_columns = [
        column for column in frame.columns
        if column.strip().casefold() == "masked_pan"
    ]
    return frame.drop(columns=pan_columns)


def load_labels(path: Path) -> pd.DataFrame:
    """Load labels separately from transaction features."""
    return pd.read_csv(path)
