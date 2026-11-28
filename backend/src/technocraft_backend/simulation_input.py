"""Dependency-free validation shared by the host launcher and replay container."""

import csv
import hashlib
import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

FIELDS = (
    "merchant_id",
    "masked_pan",
    "transaction_date",
    "amount",
    "payment_channel",
    "transaction_status",
    "merchant_category",
)


def load_input(path, days=None):
    path = Path(path)
    rows = []
    previous = None
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("Replay CSV columns do not match the transaction contract")
        for number, row in enumerate(reader, 1):
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError
                stamp = datetime.fromisoformat(row["transaction_date"])
                amount = Decimal(row["amount"]) if row["amount"] else None
                if stamp.tzinfo or (amount is not None and not amount.is_finite()):
                    raise ValueError
                if amount is not None and (
                    abs(amount) >= Decimal("1e16") or amount.as_tuple().exponent < -2
                ):
                    raise ValueError
                if not row["merchant_id"] or not row["transaction_status"] or not row["masked_pan"]:
                    raise ValueError
            except (ValueError, InvalidOperation, TypeError):
                raise ValueError(f"Invalid replay fields at CSV data row {number}") from None
            if previous and stamp < previous:
                raise ValueError(f"Replay CSV is not chronological at data row {number}")
            previous = stamp
            rows.append({**row, "number": number, "stamp": stamp, "decimal": amount})
    if not rows or (days is not None and days < 1):
        raise ValueError("Replay requires transactions and a positive day count")
    first = rows[0]["stamp"].date()
    if days is not None:
        rows = [r for r in rows if (r["stamp"].date() - first).days < days]
    return rows, hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delays(low, high):
    if not all(math.isfinite(v) for v in (low, high)) or not 0 <= low <= high:
        raise ValueError("Delays must be finite and satisfy 0 <= min-delay <= max-delay")
