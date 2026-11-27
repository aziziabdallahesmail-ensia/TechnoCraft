"""One fresh process per inference run, isolating the engine's mutable config globals."""

import pickle
import sys
from pathlib import Path

from .anomaly_results import SIGNAL_TO_TYPE, explanation_from_facts
from .detection_inputs import json_safe


def evaluate(inputs, run_id):
    from .ml.pipeline.run import run_pipeline

    result = run_pipeline(with_forecast=False, verbose=False, inputs=inputs, persist=False)
    lineage = (
        inputs.lineage
        if inputs is not None
        else {
            "training_cutoff": result.daily.loc[result.daily.split == "train", "date_str"].max(),
            "cutoff": result.daily.date_str.max(),
        }
    )
    episodes = []
    for ep in result.episodes.to_dict("records"):
        days = result.daily[result.daily.episode_id == ep["episode_id"]]
        peak = days.sort_values("anomaly_score").iloc[-1]
        external_id = f"{run_id}:{ep['episode_id']}"
        facts = result.facts[(ep["merchant_id"], peak.date_str)]
        source_split = "train" if ep["start"] <= lineage["training_cutoff"] else "live"
        payload = {
            "id": external_id,
            "merchant_id": ep["merchant_id"],
            "period": {"start_date": ep["start"], "end_date": ep["end"]},
            "anomaly_type": SIGNAL_TO_TYPE.get(ep["signal"], "ATYPICAL_SURGE"),
            "score": round(float(ep["peak_score"]) / 100, 4),
            "criticality": ep["criticality"].lower(),
            "engine_signal": ep["signal"],
            "days": int(ep["days"]),
            "merchant_category": peak.merchant_category,
            "source_split": source_split,
            "run_id": run_id,
            "cutoff": lineage["cutoff"],
        }
        explanation = explanation_from_facts(facts, peak, peak.date_str)
        episodes.append({"payload": payload, "explanation": explanation, "facts": facts})
    daily = result.daily.copy()
    daily["episode_id"] = daily.episode_id.map(
        lambda value: f"{run_id}:{value}" if isinstance(value, str) else None
    )
    return json_safe(
        {
            "days": daily.to_dict("records"),
            "episodes": episodes,
            "meta": result.meta,
            "systemic": result.systemic,
        }
    )


def main():
    # Files are created by the supervisor in a private temporary directory; never user inputs.
    source, target, run_id = sys.argv[1:]
    with Path(source).open("rb") as file:
        inputs = pickle.load(file)
    result = evaluate(inputs, run_id)
    with Path(target).open("wb") as file:
        pickle.dump(result, file)


if __name__ == "__main__":
    main()
