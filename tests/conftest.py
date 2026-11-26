import csv
import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from technocraft_backend.db import Store
from technocraft_backend.preprocessing import fit

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="session")
def training_rows():
    with (DATA / "X_train_transactions.csv").open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


@pytest.fixture(scope="session")
def artifact(training_rows):
    return fit(training_rows)


@pytest.fixture
def store(artifact):
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to an isolated technocraft_test database")
    if not conninfo_to_dict(dsn).get("dbname", "").startswith("technocraft_test"):
        pytest.fail("Integration tests require a database named technocraft_test*")
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            "drop schema if exists pipeline,feast_offline,feast_online,feast_registry cascade"
        )
        conn.execute(
            "drop table if exists public.training_transactions,public.training_labels cascade"
        )
    database = Store(dsn).open()
    database.bootstrap()
    database.save_artifact(artifact)
    yield database
    database.close()


@pytest.fixture
def row(training_rows):
    result = next(dict(row) for row in training_rows if row["amount"])
    result.update(id=1, source_split="train")
    return result
