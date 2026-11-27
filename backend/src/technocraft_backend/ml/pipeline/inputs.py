"""Prepared input transport, independent of model fitting dependencies."""

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class ModelInputs:
    """Runtime supplies Feast data without changing model calculations."""

    transactions: pd.DataFrame
    merchant_days: pd.DataFrame
    labels: pd.DataFrame
    template: pd.DataFrame | None = None
    cleaning: list = field(default_factory=list)
    lineage: dict = field(default_factory=dict)
