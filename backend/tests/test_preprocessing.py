from datetime import UTC, datetime
from decimal import Decimal

import pytest

from technocraft_backend.cdc import decode
from technocraft_backend.preprocessing import (
    CATEGORICAL,
    InvalidRecord,
    fit,
    timestamp,
    transform,
)


def test_official_training_shape_and_duplicates(artifact, training_rows):
    assert artifact.training_rows == 24582
    assert artifact.unique_training_rows == 24429
    assert len(artifact.feature_names) == 28
    assert fit(reversed(training_rows)).checksum == artifact.checksum


def test_training_only_fit(training_rows, artifact):
    future = dict(
        training_rows[0],
        source_split="test",
        amount="999999999",
        payment_channel="unseen future channel",
    )
    assert fit([*training_rows, future]).checksum == artifact.checksum


def test_card_free_hosted_import_keeps_official_artifact_and_quality_metadata(
    training_rows, artifact
):
    rows = [
        {key: value for key, value in row.items() if key != "masked_pan"} for row in training_rows
    ]
    assert fit(rows).checksum == artifact.checksum
    cleaned = transform(rows[0], artifact)
    assert "card_identifier_unavailable" in cleaned.quality_flags
    assert list(cleaned.features) == artifact.feature_names
    # When available, card information still participates in exact-repeat detection.
    first = transform(training_rows[0], artifact)
    second = transform(dict(training_rows[0], masked_pan="different-test-identifier"), artifact)
    assert first.fingerprint != second.fingerprint


def test_missing_unknown_and_amount_policy(row, artifact):
    clean = transform(
        dict(row, amount=None, payment_channel="", merchant_category="new category"), artifact
    )
    assert clean.amount == Decimal(artifact.median_amount)
    assert {"amount_imputed", "payment_channel_missing", "merchant_category_unknown"} <= set(
        clean.quality_flags
    )
    assert clean.features["payment_channel_00"] == 1
    assert clean.features["merchant_category_01"] == 1
    for field in CATEGORICAL:
        assert sum(value for name, value in clean.features.items() if name.startswith(field)) == 1
    assert list(clean.features) == artifact.feature_names
    assert transform(dict(row, amount="-25.50"), artifact).amount == Decimal("-25.50")
    assert transform(dict(row, amount="600000"), artifact).amount == Decimal("600000")


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"merchant_id": " "}, "missing_merchant_id"),
        ({"transaction_date": "invalid"}, "invalid_timestamp"),
        ({"amount": "NaN"}, "nonfinite_amount"),
        ({"amount": "Infinity"}, "nonfinite_amount"),
    ],
)
def test_invalid_rows_are_not_silently_imputed(row, artifact, change, reason):
    with pytest.raises(InvalidRecord, match=reason):
        transform(dict(row, **change), artifact)


def test_local_midnight_and_debezium_microtimestamp(row, artifact):
    naive = datetime(2026, 9, 1, 0, 1, 2)
    encoded = int((naive - datetime(1970, 1, 1)).total_seconds() * 1_000_000)
    assert timestamp(encoded, cdc=True) == datetime(2026, 8, 31, 23, 1, 2, tzinfo=UTC)
    clean = transform(dict(row, transaction_date=encoded), artifact, cdc=True)
    assert (
        clean.features["day_of_month"],
        clean.features["month"],
        clean.features["hour"],
        clean.features["minute"],
        clean.features["second"],
    ) == (1, 9, 0, 1, 2)
    assert clean.fingerprint == transform(dict(row, transaction_date=naive), artifact).fingerprint


def test_decoder_never_echoes_bad_payload():
    with pytest.raises(InvalidRecord, match="invalid_cdc_envelope"):
        decode(b'{"private": "do not log this"}', "source", 0, 1)
    assert decode(None, "source", 0, 2) is None
