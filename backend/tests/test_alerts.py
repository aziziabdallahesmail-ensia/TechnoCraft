"""Critical-anomaly email alerts: accounts, dispatch rules, message content and API."""

import smtplib
import uuid
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from technocraft_backend import alerts
from technocraft_backend.config import Settings

SETTINGS = Settings(
    database_url="postgresql://unused",
    api_token="private-alerts-test-token",
    smtp_host="mail.test",
    smtp_port=1025,
    smtp_security="none",
    console_url="https://console.satim.test",
)


def episode(
    merchant="MER-5940",
    start=date(2026, 10, 22),
    end=date(2026, 10, 23),
    level="critical",
    signal="SPIKE_DECLINED",
    episode_id=None,
    run_id=None,
):
    episode_id = episode_id or f"{uuid.uuid4()}:EP-0001"
    return {
        "id": episode_id,
        "run_id": run_id,
        "merchant_id": merchant,
        "start_date": start,
        "end_date": end,
        "score": 0.95,
        "payload": {
            "id": episode_id,
            "merchant_id": merchant,
            "period": {"start_date": str(start), "end_date": str(end)},
            "anomaly_type": "SPIKE_DECLINED",
            "engine_signal": signal,
            "criticality": level,
            "score": 0.95,
            "merchant_category": "Food & Dining",
        },
        "explanation": {
            "explanation": f"{merchant}'s rejection rate rose sharply: 31% instead of about 3%.",
            "recommended_action": "Network Ops — check the acquiring host.",
            "affected_indicator": "Rejection rate",
            "observed_value": "0.31",
            "reference_value": "0.03",
            "estimated_impact_dzd": "125000",
        },
    }


# ---------------------------------------------------------------- unit


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("ops@satim.dz", True),
        ("first.last+alerts@mail.example.com", True),
        ("no-at-sign", False),
        ("a@b", False),
        ("Name <ops@satim.dz>", False),
        ("ops@satim.dz, other@x.dz", False),
    ],
)
def test_email_validation(value, ok):
    assert alerts.valid_email(value) is ok


def test_episode_message_is_actionable_and_card_free():
    subject, text, html = alerts.episode_message(SETTINGS, episode())
    assert subject == "Critical anomaly: Rejection rate spike at MER-5940 (22 Oct)"
    for content in (text, html):
        assert "MER-5940" in content and "Food &" in content
        assert "Network Ops" in content
        assert "125,000 DZD" in content
    assert "https://console.satim.test/anomalies/" in text
    assert "masked_pan" not in text and "card" not in text.lower()
    # Values are escaped in the HTML part.
    _, _, html = alerts.episode_message(SETTINGS, episode(merchant="<b>MER</b>"))
    assert "<b>MER</b>" not in html and "&lt;b&gt;MER&lt;/b&gt;" in html


def test_digest_lists_every_episode_in_one_email():
    episodes = [
        episode(merchant="MER-1"),
        episode(merchant="MER-2", signal="INTERRUPTION"),
        episode(merchant="MER-2", start=date(2026, 10, 23)),
    ]
    subject, text, html = alerts.digest_message(SETTINGS, episodes)
    assert subject == "3 critical anomalies across 2 merchants"
    assert text.count("https://console.satim.test/anomalies/") == 3
    assert "anomalies?criticality=critical" in html
    assert all(m in html for m in ("MER-1", "MER-2"))


def test_episode_message_shows_rates_as_percentages():
    _, text, _ = alerts.episode_message(SETTINGS, episode())
    assert "Rejection rate: 31.0% (usual 3.0%)" in text
    assert "Period: Thu 22 Oct 2026 – Fri 23 Oct 2026" in text


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("SATIM Monitor <alerts@satim.dz>", ("SATIM Monitor", "alerts@satim.dz")),
        ("SATIM Monitor alerts@satim.dz", ("SATIM Monitor", "alerts@satim.dz")),
        ("alerts@satim.dz", ("SATIM Monitor", "alerts@satim.dz")),
        ("SATIM Monitor", ("SATIM Monitor", "login@satim.dz")),
    ],
)
def test_sender_identity_tolerates_missing_brackets(configured, expected):
    settings = replace(SETTINGS, alert_sender=configured, smtp_username="login@satim.dz")
    assert alerts.sender_identity(settings) == expected


def test_messages_carry_the_headers_of_a_legitimate_notification():
    settings = replace(SETTINGS, alert_sender="SATIM Monitor alerts@satim.dz")
    message = alerts.build_message(
        settings, ["a@satim.dz"], *alerts.episode_message(settings, episode())
    )
    assert message["From"] == "SATIM Monitor <alerts@satim.dz>"
    assert message["Reply-To"] == "SATIM Monitor <alerts@satim.dz>"
    assert message["Message-ID"].endswith("@satim.dz>")
    assert message["Date"] and message["Auto-Submitted"] == "auto-generated"
    html = message.get_body(("html",)).get_content()
    assert html.startswith("<!DOCTYPE html>") and '<html lang="en">' in html
    with pytest.raises(alerts.AlertError, match="ALERT_SENDER"):
        alerts.build_message(
            replace(SETTINGS, alert_sender="nobody"), ["a@satim.dz"], "s", "t", "h"
        )


def test_digest_is_capped_and_ranked():
    episodes = [episode(merchant=f"MER-{i:02d}") for i in range(25)]
    for i, e in enumerate(episodes):
        e["score"] = i / 100
    _, text, html = alerts.digest_message(SETTINGS, episodes)
    assert "and 5 more" in text and "and 5 more in the console" in html
    assert text.index("MER-24") < text.index("MER-23")  # highest score first
    assert "MER-00" not in text


def test_alert_key_is_stable_across_runs():
    first = episode(episode_id="run-a:EP-0003", end=date(2026, 10, 22))
    later = episode(episode_id="run-b:EP-0001", end=date(2026, 10, 24))
    assert alerts.alert_key("v1", first) == alerts.alert_key("v1", later)
    assert alerts.alert_key("v1", first) != alerts.alert_key("v1", episode(signal="DROP_VOLUME"))


class FakeSMTP:
    sent: list = []
    fail = None

    def __init__(self, host, port, timeout):
        self.calls = [("connect", host, port)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def starttls(self, context):
        self.calls.append("starttls")

    def login(self, user, password):
        if self.fail == "auth":
            raise smtplib.SMTPAuthenticationError(535, b"server says secret things")

    def send_message(self, message):
        if self.fail == "down":
            raise ConnectionRefusedError("server internals")
        FakeSMTP.sent.append(message)


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    return FakeSMTP


def test_send_builds_a_multipart_message(smtp):
    alerts.send(
        SETTINGS, ["a@satim.dz", "b@satim.dz"], *alerts.episode_message(SETTINGS, episode())
    )
    (message,) = smtp.sent
    assert message["To"] == "a@satim.dz, b@satim.dz"
    assert message["From"] == "SATIM Monitor <alerts@satim.local>"
    assert {part.get_content_type() for part in message.iter_parts()} == {
        "text/plain",
        "text/html",
    }


@pytest.mark.parametrize(
    ("failure", "message"),
    [("auth", "rejected the SMTP username or password"), ("down", "could not be reached")],
)
def test_send_errors_hide_server_output(smtp, failure, message):
    smtp.fail = failure
    with pytest.raises(alerts.AlertError) as caught:
        alerts.send(
            replace(SETTINGS, smtp_username="alerts", smtp_password="pw"),
            ["a@satim.dz"],
            "s",
            "t",
            "<p>h</p>",
        )
    assert message in str(caught.value)
    assert "secret" not in str(caught.value) and "internals" not in str(caught.value)


def test_send_requires_configuration():
    with pytest.raises(alerts.AlertError, match="not configured"):
        alerts.send(replace(SETTINGS, smtp_host=""), ["a@satim.dz"], "s", "t", "h")


# ---------------------------------------------------------------- database


def completed_run(store, episodes, cutoff=date(2026, 10, 24)):
    run_id = uuid.uuid4()
    with store.connection() as conn:
        conn.execute(
            "insert into pipeline.detection_runs"
            "(id,version,revision,cutoff,fingerprint,state,lineage,completed_at) "
            "values (%s,'v1',1,%s,%s,'completed','{}',now())",
            (run_id, cutoff, str(run_id)),
        )
        for e in episodes:
            e["run_id"] = run_id
            e["id"] = e["payload"]["id"] = f"{run_id}:{e['id'].split(':')[-1]}"
            conn.execute(
                "insert into pipeline.detection_episodes"
                "(id,run_id,merchant_id,start_date,end_date,score,payload,explanation,facts) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,'{}')",
                (
                    e["id"],
                    run_id,
                    e["merchant_id"],
                    e["start_date"],
                    e["end_date"],
                    e["score"],
                    Jsonb(e["payload"]),
                    Jsonb(e["explanation"]),
                ),
            )
    return run_id


def batch():
    return [
        episode(episode_id="x:EP-0001"),  # critical, recent -> alerted
        episode(
            episode_id="x:EP-0002",
            merchant="MER-1000",
            start=date(2026, 10, 1),
            end=date(2026, 10, 2),
        ),  # critical but historical -> skipped
        episode(episode_id="x:EP-0003", merchant="MER-2000", level="high"),  # not critical
    ]


class Recorder:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, settings, recipients, subject, text, html):
        self.calls.append((recipients, subject))
        if self.fail:
            raise alerts.AlertError("The mail server could not be reached (TimeoutError)")


@pytest.mark.integration
def test_admin_accounts_are_unique_by_email(store):
    with store.connection() as conn:
        admin = alerts.create_admin(conn, " Amina ", "Amina@SATIM.dz")
        assert admin["name"] == "Amina" and admin["receives_alerts"]
        with pytest.raises(LookupError):
            alerts.create_admin(conn, "Other", "amina@satim.dz")
        with pytest.raises(ValueError):
            alerts.create_admin(conn, "Bad", "not-an-email")
        muted = alerts.create_admin(conn, "Karim", "karim@satim.dz", receives_alerts=False)
        assert [a["email"] for a in alerts.admins(conn, receiving_only=True)] == ["Amina@SATIM.dz"]
        updated = alerts.update_admin(conn, muted["id"], {"receives_alerts": True})
        assert updated["receives_alerts"]
        assert alerts.delete_admin(conn, muted["id"])
        assert not alerts.delete_admin(conn, muted["id"])


@pytest.mark.integration
def test_only_new_recent_critical_episodes_are_emailed_once(store):
    settings = replace(SETTINGS, database_url=store.pool.conninfo)
    completed_run(store, batch())
    send = Recorder()

    # Alerts wait (nothing recorded) until someone can be told and mail is configured.
    assert alerts.dispatch(settings, store, sender=send)["state"] == "no_recipients"
    with store.connection() as conn:
        alerts.create_admin(conn, "Amina", "amina@satim.dz")
        alerts.create_admin(conn, "Muted", "muted@satim.dz", receives_alerts=False)
    unconfigured = replace(settings, smtp_host="")
    assert alerts.dispatch(unconfigured, store, sender=send)["state"] == "mail_not_configured"
    assert send.calls == []

    result = alerts.dispatch(settings, store, sender=send)
    assert result["sent"] == 1 and result["failed"] == 0
    ((recipients, subject),) = send.calls
    assert recipients == ["amina@satim.dz"]
    assert "MER-5940" in subject and subject.startswith("Critical anomaly:")

    # Same episode in a later run (new id, longer period): no second email.
    completed_run(store, [episode(episode_id="y:EP-0001", end=date(2026, 10, 24))])
    assert alerts.dispatch(settings, store, sender=send)["state"] == "idle"
    assert len(send.calls) == 1
    with store.connection() as conn:
        (row,) = alerts.recent(conn)
    assert row["state"] == "sent" and row["recipients"] == 1 and row["merchant_id"] == "MER-5940"
    assert alerts.dispatch(replace(settings, alerts_enabled=False), store)["state"] == "disabled"


@pytest.mark.integration
def test_several_new_critical_episodes_share_one_email(store):
    settings = replace(SETTINGS, database_url=store.pool.conninfo)
    completed_run(
        store,
        [
            episode(episode_id="x:EP-0001"),
            episode(episode_id="x:EP-0002", merchant="MER-7777", signal="INTERRUPTION"),
        ],
    )
    with store.connection() as conn:
        alerts.create_admin(conn, "Amina", "amina@satim.dz")
        alerts.create_admin(conn, "Karim", "karim@satim.dz")
    send = Recorder()
    assert alerts.dispatch(settings, store, sender=send)["sent"] == 2
    # One message per administrator, so nobody sees the other addresses.
    assert [recipients for recipients, _ in send.calls] == [["amina@satim.dz"], ["karim@satim.dz"]]
    assert {subject for _, subject in send.calls} == {"2 critical anomalies across 2 merchants"}
    with store.connection() as conn:
        assert {r["state"] for r in alerts.recent(conn)} == {"sent"}


class FailFor(Recorder):
    def __init__(self, bad):
        super().__init__()
        self.bad = bad

    def __call__(self, settings, recipients, subject, text, html):
        self.calls.append((recipients, subject))
        if recipients[0] == self.bad:
            raise alerts.AlertError("The mail server refused the recipient address")


@pytest.mark.integration
def test_one_bad_address_does_not_block_the_other_administrators(store):
    settings = replace(SETTINGS, database_url=store.pool.conninfo)
    completed_run(store, [episode(episode_id="x:EP-0001")])
    with store.connection() as conn:
        alerts.create_admin(conn, "Amina", "amina@satim.dz")
        alerts.create_admin(conn, "Typo", "typo@satim.dz")
    send = FailFor("typo@satim.dz")
    assert alerts.dispatch(settings, store, sender=send)["sent"] == 1
    with store.connection() as conn:
        (row,) = alerts.recent(conn)
    assert row["state"] == "sent" and row["recipients"] == 1
    assert row["error"].startswith("1 of 2 recipients failed")
    # Delivered to someone: not resent on the next cycle.
    assert alerts.dispatch(settings, store, sender=send)["state"] == "idle"


@pytest.mark.integration
def test_failed_alerts_are_retried_then_given_up(store):
    settings = replace(SETTINGS, database_url=store.pool.conninfo)
    completed_run(store, [episode(episode_id="x:EP-0001")])
    with store.connection() as conn:
        alerts.create_admin(conn, "Amina", "amina@satim.dz")
    failing = Recorder(fail=True)
    for attempt in range(1, alerts.MAX_ATTEMPTS + 1):
        assert alerts.dispatch(settings, store, sender=failing)["failed"] == 1
        with store.connection() as conn:
            (row,) = alerts.recent(conn)
        assert row["state"] == "failed" and row["attempts"] == attempt
        assert "could not be reached" in row["error"]
    assert alerts.dispatch(settings, store, sender=failing)["state"] == "idle"
    assert len(failing.calls) == alerts.MAX_ATTEMPTS


@pytest.mark.integration
def test_alert_routes(store, monkeypatch):
    from test_pipeline import RecordingFeatures

    from technocraft_backend.api import create_app

    settings = replace(SETTINGS, database_url=store.pool.conninfo)
    sent = []
    monkeypatch.setattr(alerts, "send", lambda s, to, *_: sent.append(to))
    app = create_app(settings, store=store, features=RecordingFeatures())
    with TestClient(app) as client:
        assert client.get("/alerts/status").status_code == 401
        client.headers["Authorization"] = f"Bearer {settings.api_token}"
        created = client.post("/alerts/admins", json={"name": "Amina", "email": "amina@satim.dz"})
        assert created.status_code == 201, created.text
        admin_id = created.json()["id"]
        assert (
            client.post(
                "/alerts/admins", json={"name": "Dup", "email": "AMINA@satim.dz"}
            ).status_code
            == 409
        )
        assert (
            client.post("/alerts/admins", json={"name": "Bad", "email": "nope"}).status_code == 422
        )
        status = client.get("/alerts/status").json()
        assert status["mail_configured"] and status["rule"] == "critical"
        assert [a["email"] for a in status["admins"]] == ["amina@satim.dz"]
        patched = client.patch(f"/alerts/admins/{admin_id}", json={"receives_alerts": False})
        assert patched.status_code == 200 and patched.json()["receives_alerts"] is False
        assert client.post(f"/alerts/admins/{admin_id}/test").json()["sent"]
        assert sent == [["amina@satim.dz"]]
        assert client.delete(f"/alerts/admins/{admin_id}").status_code == 204
        assert client.delete(f"/alerts/admins/{admin_id}").status_code == 404
        assert client.post(f"/alerts/admins/{uuid.uuid4()}/test").status_code == 404
        assert client.get("/alerts/admins/not-a-uuid").status_code in (404, 405)
