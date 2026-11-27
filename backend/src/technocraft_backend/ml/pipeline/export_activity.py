"""Exports the hourly activity aggregates behind the console's maps (no card data).

The containers serve stored results only, so the engine writes ``artifacts/insights/activity.json``
with counts aggregated from the cleaned train + test transactions (the same timeline the anomaly
engine scored):

* ``channel_hour``   per day, channel and hour: payments and rejected payments
                     (channel x day and channel x hour rejection maps, Root cause screen)
* ``merchant_hour``  per merchant, day and hour: accepted / rejected / other payments
                     (hour x day map of a merchant, hour-by-hour chart of an anomaly day)

Only counts are written: no amounts per payment, no card token, no issuer.

    cd backend
    uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.export_activity
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd

from .cleaning import load_all
from .export_insights import insights_dir
from .features import CHANNELS


def build(tx: pd.DataFrame) -> dict:
    tx = tx.assign(day=pd.to_datetime(tx.date).dt.strftime("%Y-%m-%d"),
                   status=tx.transaction_status.str.lower())
    tx["declined"] = (tx.status == "declined").astype(int)
    tx["accepted"] = (tx.status == "accepted").astype(int)
    tx["other"] = 1 - tx.declined - tx.accepted
    channel = tx.payment_channel.where(tx.payment_channel.isin(CHANNELS), "Unknown")
    ch_index = {c: i for i, c in enumerate(CHANNELS)}
    ch = (tx.assign(ch=channel.map(ch_index)).groupby(["day", "ch", "hour"])
          .agg(n=("declined", "size"), dec=("declined", "sum")).reset_index())
    mh = (tx.groupby(["merchant_id", "day", "hour"])
          .agg(acc=("accepted", "sum"), dec=("declined", "sum"), oth=("other", "sum")).reset_index())
    return {
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "channels": CHANNELS,
        "first_date": tx.day.min(),
        "last_date": tx.day.max(),
        "channel_hour": {"columns": ["day", "channel", "hour", "n", "declined"],
                         "rows": ch[["day", "ch", "hour", "n", "dec"]].astype(object).values.tolist()},
        "merchant_hour": {"columns": ["merchant_id", "day", "hour", "accepted", "declined", "other"],
                          "rows": mh[["merchant_id", "day", "hour", "acc", "dec", "oth"]].astype(object).values.tolist()},
    }


def main() -> None:
    tx, _, _, _ = load_all()
    payload = build(tx)
    path = insights_dir() / "activity.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":"), default=int))
    print(f"wrote {path} ({path.stat().st_size / 1024:.0f} kB, "
          f"{len(payload['channel_hour']['rows'])} channel-hours, {len(payload['merchant_hour']['rows'])} merchant-hours)")


if __name__ == "__main__":
    main()
