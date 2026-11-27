"""Engine results container, importable without the ML stack (scipy / sklearn / torch)."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class Results:
    tx: pd.DataFrame
    daily: pd.DataFrame
    labels: pd.DataFrame
    systemic: list
    members: pd.DataFrame
    facts: dict
    episodes: pd.DataFrame
    cleaning: list
    forecast: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)
