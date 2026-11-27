"""Produces the 7-day forecasts served by the console without re-running the anomaly engine.

Reads the stored merchant-day scores (``artifacts/merchant_day_scores.csv``: daily activity plus
the engine's anomaly flags, so forecasters are trained on normal days only), trains and backtests
the forecaster selected in ``artifacts/model_selection.json`` (``forecast.members``) for both
targets, and writes ``artifacts/insights/forecast_{n_tx,amt_acc}.json`` + ``meta.json``.
The submission file and every other artifact are left untouched.

    cd backend
    uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.forecast_only
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from .. import config
from ..extensions.forecast import run_forecast
from .export_insights import _write, build_forecast, insights_dir
from .zoo import load_selection

TARGETS = ("n_tx", "amt_acc")


def main() -> None:
    t0 = time.time()
    log = lambda *a: print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)
    scores = pd.read_csv(Path(config.ARTIFACT_DIR) / "merchant_day_scores.csv",
                         dtype={"merchant_id": str, "date_str": str})
    scores["date"] = pd.to_datetime(scores["date"])
    sel = load_selection()
    log(f"{len(scores):,} merchant-days; forecast members {sel['forecast_members']} ({sel['source']})")
    written = []
    for target in TARGETS:
        fr = run_forecast(scores, target)
        if fr["members"] != list(sel["forecast_members"]):
            log(f"WARNING {target}: served {fr['members']} instead of the selection "
                f"(unavailable: {fr['metrics'].get('unavailable_members')})")
        path = _write(f"forecast_{target}.json", build_forecast(fr))
        written.append(target)
        m = fr["metrics"]
        log(f"{target}: test WAPE {m.get('wape_model')} vs seasonal-naive {m.get('wape_seasonal_naive')}, "
            f"calibrated 80% coverage {m.get('coverage80_calibrated')} -> {path.name}")
    meta_path = insights_dir() / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
    meta.update(forecast_targets=written, forecast_built_at=datetime.now().isoformat(timespec="seconds"),
                forecast_members=list(sel["forecast_members"]))
    meta.setdefault("built_at", meta["forecast_built_at"])
    _write("meta.json", meta)
    log("done")


if __name__ == "__main__":
    main()
