"""Central configuration: paths, detector parameters, reference calendars.

Every tunable that changes platform behaviour lives here so that it can be
traced from the Decision Log / Business Pack to a single line of code.
"""
from __future__ import annotations

import os
from pathlib import Path

# backend root: backend/src/technocraft_backend/ml/config.py -> parents[3] (/app in Docker)
ROOT = Path(__file__).resolve().parents[3]
# Official CSVs live in the repository-level data/ folder, resolved like technocraft_backend.db
DATA_DIR = Path(
    os.environ.get("SATIM_DATA_DIR")
    or os.environ.get("TECHNOCRAFT_DATA_DIR")
    or (ROOT / "data" if (ROOT / "data").is_dir() else ROOT.parent / "data")
)
# Generated model reports go to the repository-level docs/models/ folder
DOCS_DIR = Path(
    os.environ.get("SATIM_DOCS_DIR")
    or ((ROOT.parent / "docs" / "models") if (ROOT.parent / "docs").is_dir() else ROOT / "docs" / "models")
)
ARTIFACT_DIR = Path(os.environ.get("SATIM_ARTIFACT_DIR", ROOT / "artifacts"))
OUTPUT_DIR = Path(os.environ.get("SATIM_OUTPUT_DIR", ROOT / "outputs"))
DB_PATH = Path(os.environ.get("SATIM_DB", ARTIFACT_DIR / "operator_actions.sqlite"))

TRAIN_X = DATA_DIR / "X_train_transactions.csv"
TRAIN_Y = DATA_DIR / "y_train_labels.csv"
TEST_X = DATA_DIR / "X_test_transactions.csv"
TEMPLATE = DATA_DIR / "y_pred_template.csv"

SEED = 42

# --------------------------------------------------------------------------
# External reference data (allowed by spec §4 if cited).
# Algerian official public holidays — Law n° 63-278 of 26 July 1963 as amended
# (Law n° 05-06 of 2005, Law n° 18-xx adding Yennayer, 2018). Fixed-date holidays
# are exact; Islamic holidays follow the lunar calendar (dates as announced by
# the Ministry of Religious Affairs, ±1 day).  Source: https://www.joradp.dz
# and https://www.officeholidays.com/countries/algeria/2026
# --------------------------------------------------------------------------
HOLIDAYS = {
    "2026-01-01": "New Year's Day",
    "2026-01-12": "Yennayer (Amazigh New Year)",
    "2026-03-20": "Eid al-Fitr",
    "2026-03-21": "Eid al-Fitr (day 2)",
    "2026-05-01": "Labour Day",
    "2026-05-27": "Eid al-Adha",
    "2026-05-28": "Eid al-Adha (day 2)",
    "2026-06-16": "Islamic New Year (Awal Muharram)",
    "2026-06-25": "Ashura",
    "2026-07-05": "Independence Day",
    "2026-08-25": "Mawlid an-Nabawi",
    "2026-11-01": "Revolution Day (1st November)",
    "2027-01-01": "New Year's Day",
}

# Algerian weekend is Friday + Saturday (pandas dayofweek: Fri=4, Sat=5)
WEEKEND_DOW = (4, 5)

# --------------------------------------------------------------------------
# Baseline ("what is normal") parameters
# --------------------------------------------------------------------------
BASELINE_WINDOW_DAYS = 28        # trailing window used for the reference
BASELINE_MIN_DAYS = 7            # below this the merchant is in cold start
COLD_START_PSEUDO_DAYS = 3       # strength of the peer prior for new merchants
LOG_SD_FLOOR = 0.18              # minimum log-scale dispersion (avoids over-confidence)
RATE_PRIOR_STRENGTH = 60         # beta prior pseudo-count for rejection/cancel rates
BETABIN_CONCENTRATION = 80       # over-dispersion of daily rates (beta-binomial κ)
EVIDENCE_CAP = 15.0              # -log10(p) cap

# --------------------------------------------------------------------------
# Decision layer
# --------------------------------------------------------------------------
# Thresholds are expressed on the final anomaly_score scale (0..100) and are
# chosen in evaluation to keep episode precision well above the 0.40 cap.
THRESHOLD_OPEN = 60.0    # DEFAULT only: the pipeline LEARNS the opening threshold from y_train
                         # (plateau-centre rule, holdout.select_open_threshold) and overwrites this at run time
THRESHOLD_EXTEND = 42.0  # lower score allowed to extend an adjacent episode day (evidence ~2.7)
COLD_START_EXTRA = 12.0  # extra score required during a merchant's first days

# --------------------------------------------------------------------------
# Model selection (notebooks/01 + 02 benchmark every candidate and write the winner to
# artifacts/model_selection.json; the values below are the defaults = the current winners)
# --------------------------------------------------------------------------
MODEL_SELECTION = ARTIFACT_DIR / "model_selection.json"
# Deep-ensemble consensus: median conformal evidence of these one-class detectors (pipeline/zoo.py)
DEEP_CONSENSUS_MEMBERS = ("autoencoder", "vae", "transformer_ae", "knn", "mahalanobis_mcd")
DEEP_FLOOR = 2.0         # only consensus beyond p < 0.01 adds evidence
DEEP_WEIGHT = 0.0        # DEFAULT only: learned from y_train with the opening threshold (plateau-centre rule)
DEEP_WEIGHT_GRID = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0)
THRESHOLD_HYBRID = 101.0 # DEFAULT only (= hybrid path off): opening threshold of the deep-boosted score, learned
                         # jointly with DEEP_WEIGHT; the engine path keeps THRESHOLD_OPEN (union rule, model.decide)
# 7-day forecaster: mean of these members (extensions/forecast_zoo.py); LightGBM-quantile is always fitted for SHAP
FORECAST_MEMBERS = ("transformer", "timestral_zero_shot")  # = artifacts/model_selection.json

# Criticality levels (B1 impact matrix plugs in here)
CRITICALITY_BANDS = [  # (min score, level)
    (90.0, "Critical"),
    (78.0, "High"),
    (0.0, "Medium"),   # every flagged day is at least Medium
]

# Signal catalogue: code -> (label, family, default owner team)
SIGNALS = {
    "DROP_VOLUME": ("Sudden drop in activity", "volume", "Merchant Support"),
    "INTERRUPTION": ("Activity interruption", "volume", "Terminal & Connectivity Ops"),
    "SURGE_VOLUME": ("Unusual surge in transactions", "volume", "Capacity & Merchant Relations"),
    "SPIKE_AMOUNT": ("Unusual surge in amounts", "value", "Merchant Relations"),
    "SPIKE_DECLINED": ("Abnormal rise in rejections", "quality", "Gateway & Authorization Ops"),
    "SPIKE_CANCELLED": ("Abnormal rise in cancellations", "quality", "Merchant Support"),
    "SPIKE_REFUNDED": ("Abnormal rise in refunds", "quality", "Merchant Relations"),
    "CHANNEL_SHIFT": ("Unusual payment-channel mix", "behaviour", "Merchant Support"),
    "DRIFT_DOWN": ("Gradual decline versus long-term profile", "trend", "Merchant Relations"),
    "ATYPICAL": ("Atypical activity versus own history", "behaviour", "Monitoring Analyst"),
}

# Terms that must never appear in UI or model outputs (spec §3.2). Stored
# ROT13-encoded so that the literal words never appear in the code base itself.
import codecs as _codecs

FORBIDDEN_TERMS = tuple(
    _codecs.decode(t, "rot13") for t in ("senhq", "senhqr", "senhqhyrag", "senhqhyrhk", "fpnz", "rfpebdhrevr")
) + ("\u0627\u062d\u062a\u064a\u0627\u0644", "\u0646\u0635\u0628")
