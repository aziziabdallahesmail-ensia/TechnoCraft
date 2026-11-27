"""satim operator console API served from the AI engine's stored results (no database)."""

import json
import shutil

import pytest

from technocraft_backend import console
from technocraft_backend.ml import config as ml_config


@pytest.fixture(autouse=True)
def isolated_actions(tmp_path, monkeypatch):
    # incident actions are written to the engine's SQLite file: use a throw-away copy
    target = tmp_path / "operator_actions.sqlite"
    if ml_config.DB_PATH.is_file():
        shutil.copy(ml_config.DB_PATH, target)
    monkeypatch.setattr(ml_config, "DB_PATH", target)


def strict_json(value):
    return json.loads(json.dumps(value, allow_nan=False))


def test_every_read_endpoint_returns_strict_json():
    meta = strict_json(console.meta())
    assert meta["thresholds"]["open"] == 55.0
    strict_json(console.kpis(None, None, None, None, None))
    strict_json(console.series(None, None, None, None, None))
    for dim in console.DIMENSIONS:
        strict_json(console.breakdown(dim, None, None, None, None, None))
    assert len(strict_json(console.heatmap(None, None, None))) == len(meta["merchants"])
    strict_json(console.merchants(None))
    strict_json(console.merchant("MER-5940"))
    strict_json(console.brief("MER-5940", None, None, "fr"))
    strict_json(console.transactions(1, 10, None, None, None, None, None, None, "amount", True))
    strict_json(console.rootcause(None, None))
    strict_json(console.model_card())
    assert len(console.episodes()) == 32


def test_anomaly_explanations_cover_flagged_and_normal_days():
    anomalies = strict_json(
        console.anomalies(None, None, None, None, None, None, None, None, False)
    )
    assert len(anomalies) == 82
    flagged = strict_json(console.anomaly("MER-5940", "2026-10-20"))
    assert flagged["facts"]["flagged"] and flagged["xai"]["shapley"]["contributions"]
    normal = strict_json(console.anomaly("MER-5940", "2026-09-15"))
    assert normal["facts"]["flagged"] is False and normal["xai"] is not None


def test_triage_queue_and_operator_actions():
    queue = strict_json(console.incidents(None))
    assert [i["rank"] for i in queue] == list(range(1, len(queue) + 1))
    actions = console.add_action(queue[0]["incident_id"], console.ActionIn(action="ack"))
    assert actions[0]["action"] == "ack"
    assert strict_json(console.incidents(None))[0]["acknowledged"] is True


def test_assistant_answers_from_metrics_and_refuses_out_of_scope():
    answer = strict_json(console.ask(console.AskIn(question="What should I handle first?")))
    assert answer
    refused = strict_json(console.ask(console.AskIn(question="what is the weather")))
    assert "outside" in json.dumps(refused).lower()


def test_unknown_resources_and_rerun_are_explicit():
    for call in (
        lambda: console.merchant("NOPE"),
        lambda: console.anomaly("MER-5940", "1999-01-01"),
    ):
        with pytest.raises(console.HTTPException) as exc:
            call()
        assert exc.value.status_code == 404
    with pytest.raises(console.HTTPException) as exc:
        console.rerun()
    assert exc.value.status_code == 501
