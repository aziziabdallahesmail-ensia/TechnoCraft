from decimal import Decimal

import pytest

from technocraft_backend.db import ROOT

pytestmark = pytest.mark.integration


def test_amount_correction_preserves_rows_and_is_idempotent(store):
    with store.connection() as conn:
        for value in ("-12.34", "-0.01", "-9999999999999999.99", "42.50", "0", None):
            conn.execute(
                "insert into public.training_transactions "
                "(merchant_id,masked_pan,transaction_date,amount,transaction_status) "
                "values ('maintenance-test','test-only','2026-11-14 12:00',%s,'accepted')",
                (value,),
            )
        before = conn.execute("select * from public.training_transactions order by id").fetchall()

    expected = [
        {**row, "amount": abs(row["amount"]) if row["amount"] is not None else None}
        for row in before
    ]
    script = (ROOT / "db/normalize_negative_amounts.sql").read_text()
    for _ in range(2):
        with store.connection() as conn:
            conn.execute(script, prepare=False)
            actual = conn.execute(
                "select * from public.training_transactions order by id"
            ).fetchall()
        assert actual == expected
    assert actual[0]["amount"] == Decimal("12.34")


def test_feature_reset_preserves_source_registry_and_cdc(store):
    with store.connection() as conn:
        conn.execute(
            "insert into public.training_transactions "
            "(merchant_id,masked_pan,transaction_date,amount,transaction_status) "
            "values ('maintenance-test','test-only','2026-11-14 12:00',12.34,'accepted')"
        )
        conn.execute(
            "insert into public.training_labels values ('maintenance-test','2026-11-14',0,'none')"
        )
        conn.execute("create table feast_registry.maintenance_test (value integer)")
        conn.execute("insert into feast_registry.maintenance_test values (1)")
        conn.execute("create table feast_online.maintenance_test (value integer)")
        conn.execute("insert into feast_online.maintenance_test values (1)")
        conn.execute("create table feast_offline.feast_entity_df_abcdef (value integer)")
        conn.execute("insert into pipeline.debezium_signal values ('maintenance-test','test','{}')")
        conn.execute("insert into pipeline.detection_revisions(version,revision) values ('v1',1)")
        source = conn.execute("select * from public.training_transactions").fetchall()

    script = (ROOT / "db/reset_feature_store.sql").read_text()
    for _ in range(2):
        with store.connection() as conn:
            conn.execute(script, prepare=False)
            assert conn.execute("select * from public.training_transactions").fetchall() == source
            for table in ("artifacts", "detection_revisions", "cleaned_transactions"):
                assert (
                    conn.execute(f"select count(*) as n from pipeline.{table}").fetchone()["n"] == 0
                )
            assert (
                conn.execute("select count(*) as n from feast_online.maintenance_test").fetchone()[
                    "n"
                ]
                == 0
            )
            assert (
                conn.execute("select count(*) as n from public.training_labels").fetchone()["n"]
                == 1
            )
            assert (
                conn.execute("select value from feast_registry.maintenance_test").fetchone()[
                    "value"
                ]
                == 1
            )
            assert (
                conn.execute("select count(*) as n from pipeline.cdc_heartbeat").fetchone()["n"]
                == 1
            )
            assert (
                conn.execute("select count(*) as n from pipeline.debezium_signal").fetchone()["n"]
                == 1
            )
            assert (
                conn.execute(
                    "select to_regclass('feast_offline.feast_entity_df_abcdef') as name"
                ).fetchone()["name"]
                is None
            )
