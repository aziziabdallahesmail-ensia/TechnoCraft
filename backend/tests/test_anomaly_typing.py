"""Anomaly-type prediction over whole incidents (no database, Kafka or ML extras needed)."""

import pandas as pd
import pytest

from technocraft_backend import anomaly_results, anomaly_typing
from technocraft_backend.ml import config as ml_config
from technocraft_backend.schemas import ActivityFilters


@pytest.fixture(scope="module")
def scores():
    return pd.read_csv(ml_config.ARTIFACT_DIR / anomaly_results.SCORES_FILE)


@pytest.fixture(scope="module")
def labels():
    return pd.read_csv(ml_config.TRAIN_Y)


def test_every_labelled_incident_gets_its_official_type(scores, labels):
    report = anomaly_typing.evaluate(scores, labels)
    assert report["labelled_incidents"] == 7
    assert report["incident_accuracy"] == 1.0
    assert report["day_accuracy"] >= report["previous_rule_day_accuracy"]


def test_result_does_not_hinge_on_the_one_tuned_value(scores, labels):
    sensitivity = anomaly_typing.evaluate(scores, labels)["interruption_share_sensitivity"]
    assert all(sensitivity[t] == 1.0 for t in ("0.3", "0.5", "0.7", "1.0"))


def test_a_silent_day_inside_a_drop_does_not_make_it_an_interruption(scores, labels):
    lab = anomaly_typing.labelled_incidents(scores, labels)
    drop = lab[(lab.merchant_id == "MER-9151") & (lab.label == "DROP_VOLUME")]
    assert anomaly_typing.type_days(drop).eq("INTERRUPTION").any()  # alone, a day looks silent
    assert anomaly_typing.type_incidents(drop, "label_run").anomaly_type.iloc[0] == "DROP_VOLUME"


def test_type_scores_are_shares_of_evidence(scores):
    typed = anomaly_typing.type_incidents(scores[scores.is_anomaly == 1])
    for _, row in typed.iterrows():
        assert set(row.type_scores) == set(anomaly_typing.TYPES)
        assert sum(row.type_scores.values()) == pytest.approx(1.0, abs=1e-3)
        assert row.type_confidence == max(row.type_scores.values())
        assert row.anomaly_type == max(row.type_scores, key=row.type_scores.get)


def test_served_anomalies_carry_the_predicted_type():
    _, items = anomaly_results.list_anomalies(ActivityFilters(), limit=200)
    assert items and all(0 < item["type_confidence"] <= 1 for item in items)
    for item in items:
        assert item["anomaly_type"] == max(item["type_scores"], key=item["type_scores"].get)


def test_type_prediction_file_follows_the_template(scores):
    template = pd.read_csv(ml_config.TEMPLATE)
    out = anomaly_typing.predictions(scores, template)
    assert (out[["merchant_id", "date"]].values == template.values[:, :2]).all()
    submission = pd.read_csv(ml_config.OUTPUT_DIR / anomaly_results.SUBMISSION_FILE)
    assert (out.is_anomaly.values == submission.is_anomaly.values).all()
    assert set(out.anomaly_type) <= {*anomaly_typing.TYPES, anomaly_typing.NORMAL}
    assert (out.anomaly_type == anomaly_typing.NORMAL).eq(out.is_anomaly == 0).all()


def test_evidence_columns_match_the_engine():
    model = pytest.importorskip("technocraft_backend.ml.pipeline.model")
    assert set(anomaly_typing.COLUMN_TYPE) == set(model.FUSED_COLS)
    for column, kind in anomaly_typing.COLUMN_TYPE.items():
        expected = anomaly_typing.signal_type(model.SIGNAL_OF[column])
        if kind == anomaly_typing.LOSS:
            assert expected in {"DROP_VOLUME", "INTERRUPTION"}
        elif column != "e_iforest":  # isolation forest = "atypical activity"
            assert expected == kind
