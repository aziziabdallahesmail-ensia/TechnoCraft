"""Pure, deterministic preprocessing shared by snapshots, live inserts, and replays."""

import hashlib
import json
import statistics
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from .config import UserError

LOCAL_TIME = ZoneInfo("Africa/Algiers")
CATEGORICAL = ("payment_channel", "transaction_status", "merchant_category")
RAW_FIELDS = ("merchant_id", "masked_pan", "transaction_date", "amount", *CATEGORICAL)
REQUIRED_FIELDS = tuple(field for field in RAW_FIELDS if field != "masked_pan")
TIME_FIELDS = ("day_of_month", "month", "hour", "minute", "second")
MISSING = "__MISSING__"
UNKNOWN = "__UNKNOWN__"


class InvalidRecord(ValueError):
    """Contains a safe reason code, never the rejected source values."""


def text(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidRecord("invalid_text_type")
    return unicodedata.normalize("NFC", value).strip()


def amount(value: Any) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise InvalidRecord("invalid_amount")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidRecord("invalid_amount") from exc
    if not result.is_finite():
        raise InvalidRecord("nonfinite_amount")
    return result


def timestamp(value: Any, *, cdc: bool = False) -> datetime:
    try:
        if cdc and isinstance(value, int) and not isinstance(value, bool):
            # Debezium MicroTimestamp encodes a timezone-free wall clock relative to the epoch.
            # It is NOT an actual UTC instant. Localize only after reconstructing that wall clock.
            parsed = datetime(1970, 1, 1) + timedelta(microseconds=value)
        elif isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str):
            parsed = datetime.fromisoformat(value)
        else:
            raise ValueError
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=LOCAL_TIME)
        return parsed.astimezone(UTC)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InvalidRecord("invalid_timestamp") from exc


def label_date(value: Any) -> date:
    try:
        if isinstance(value, int) and not isinstance(value, bool):
            return date(1970, 1, 1) + timedelta(days=value)
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        return date.fromisoformat(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InvalidRecord("invalid_label_date") from exc


def fingerprint(row: dict, *, cdc: bool = False) -> str:
    if any(field not in row for field in REQUIRED_FIELDS):
        raise InvalidRecord("missing_source_columns")
    merchant = text(row["merchant_id"])
    if not merchant:
        raise InvalidRecord("missing_merchant_id")
    parsed_amount = amount(row["amount"])
    # Original text values participate in exact-repeat detection, before cleaning/imputation.
    values = [
        row["merchant_id"],
        row.get("masked_pan"),
        timestamp(row["transaction_date"], cdc=cdc).isoformat(),
        None if parsed_amount is None else format(parsed_amount.normalize(), "f"),
        *(row[field] for field in CATEGORICAL),
    ]
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Artifact:
    version: str
    median_amount: str
    categories: dict[str, list[str]]
    training_rows: int
    unique_training_rows: int

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "median_amount": self.median_amount,
            "categories": self.categories,
            "training_rows": self.training_rows,
            "unique_training_rows": self.unique_training_rows,
            "timezone": "Africa/Algiers",
            "normalization": "NFC+strip",
        }

    @classmethod
    def from_dict(cls, value: dict) -> "Artifact":
        return cls(
            **{
                key: value[key]
                for key in (
                    "version",
                    "median_amount",
                    "categories",
                    "training_rows",
                    "unique_training_rows",
                )
            }
        )

    @property
    def checksum(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()

    @property
    def feature_names(self) -> list[str]:
        return [
            "amount",
            *(
                f"{field}_{index:02d}"
                for field in CATEGORICAL
                for index in range(len(self.categories[field]))
            ),
            *TIME_FIELDS,
        ]

    def schema(self) -> dict:
        return {
            "version": self.version,
            "checksum": self.checksum,
            "timezone": "Africa/Algiers",
            "features": [
                {"name": name, "dtype": "float64" if name == "amount" else "int64"}
                for name in self.feature_names
            ],
            "category_mapping": {
                field: {category: f"{field}_{i:02d}" for i, category in enumerate(values)}
                for field, values in self.categories.items()
            },
        }


def fit(rows, version: str = "v1") -> Artifact:
    seen, amounts = set(), []
    vocabulary = {field: set() for field in CATEGORICAL}
    count = 0
    for row in rows:
        if row.get("source_split", "train") != "train":
            continue
        count += 1
        try:
            digest = fingerprint(row)
            categories = {field: text(row[field]) for field in CATEGORICAL}
            if any(value in (MISSING, UNKNOWN) for value in categories.values()):
                raise InvalidRecord("reserved_category")
        except InvalidRecord:
            continue
        if digest in seen:
            continue
        seen.add(digest)
        observed = amount(row["amount"])
        if observed is not None:
            amounts.append(observed)
        for field, value in categories.items():
            if value:
                vocabulary[field].add(value)
    if not amounts:
        raise UserError("No finite observed training amounts; cannot fit preprocessing")
    return Artifact(
        version=version,
        median_amount=str(statistics.median(amounts)),
        categories={
            field: [MISSING, UNKNOWN, *sorted(values)] for field, values in vocabulary.items()
        },
        training_rows=count,
        unique_training_rows=len(seen),
    )


@dataclass(frozen=True)
class Cleaned:
    fingerprint: str
    merchant_id: str
    event_timestamp: datetime
    transaction_day: date
    amount: Decimal
    categories: dict[str, str]
    quality_flags: list[str]
    source_split: str
    features: dict[str, int | float]


def transform(row: dict, artifact: Artifact, *, cdc: bool = False) -> Cleaned:
    digest = fingerprint(row, cdc=cdc)
    observed = amount(row["amount"])
    flags = []
    if row.get("masked_pan") is None:
        flags.append("card_identifier_unavailable")
    if observed is None:
        observed = Decimal(artifact.median_amount)
        flags.append("amount_imputed")
    elif observed < 0:
        flags.append("negative_amount")
    features: dict[str, int | float] = {"amount": float(observed)}
    categories = {}
    for field in CATEGORICAL:
        value = text(row[field])
        categories[field] = value or MISSING
        known = artifact.categories[field]
        if not value:
            index = 0
            flags.append(f"{field}_missing")
        elif value in known[2:]:
            index = known.index(value)
        else:
            index = 1
            flags.append(f"{field}_unknown")
        features.update({f"{field}_{i:02d}": int(i == index) for i in range(len(known))})
    event = timestamp(row["transaction_date"], cdc=cdc)
    local = event.astimezone(LOCAL_TIME)
    features.update(
        zip(
            TIME_FIELDS,
            (local.day, local.month, local.hour, local.minute, local.second),
            strict=True,
        )
    )
    split = row.get("source_split", "live")
    if split not in ("train", "test", "live"):
        raise InvalidRecord("invalid_source_split")
    return Cleaned(
        digest,
        text(row["merchant_id"]),
        event,
        local.date(),
        observed,
        categories,
        flags,
        split,
        features,
    )
