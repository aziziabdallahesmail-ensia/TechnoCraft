"""Critical-anomaly email alerts for administrator accounts.

After each detection cycle the worker calls ``dispatch``. It emails every administrator who
receives alerts about **critical** anomaly episodes of the latest completed run, once per
episode. An episode keeps its key (version, merchant, first day, engine signal) across runs,
so a re-run or a growing episode never sends the same alert twice. Only episodes that are
still recent (ending within ``alert_lookback_days`` of the run's cutoff) are alerted, so
enabling alerts never emails the historical backlog.

Alerts are merchant-level and never contain card identifiers. Mail failures are recorded and
retried on later cycles; they never interrupt detection.
"""

import logging
import re
import smtplib
import ssl
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from html import escape

logger = logging.getLogger(__name__)

EMAIL = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
MAX_ATTEMPTS = 5
ANOMALY_TYPE_LABEL = {
    "DROP_VOLUME": "Sudden activity drop",
    "SPIKE_AMOUNT": "Unusual amount surge",
    "SPIKE_DECLINED": "Rejection rate spike",
    "INTERRUPTION": "Activity interruption",
    "ATYPICAL_SURGE": "Atypical volume surge",
}


class AlertError(Exception):
    """A safe, application-authored mail error (no SMTP server output)."""


def valid_email(value: str) -> bool:
    return bool(EMAIL.fullmatch(value or ""))


def mail_configured(settings) -> bool:
    return bool(settings.smtp_host)


# ---------------------------------------------------------------- administrator accounts


def admins(conn, *, receiving_only=False) -> list[dict]:
    where = "where receives_alerts" if receiving_only else ""
    return conn.execute(
        "select id, name, email, receives_alerts, created_at from pipeline.admin_accounts "
        f"{where} order by created_at, email"
    ).fetchall()


def create_admin(conn, name: str, email: str, receives_alerts: bool = True) -> dict:
    name, email = name.strip(), email.strip()
    if not 1 <= len(name) <= 120:
        raise ValueError("Name must contain 1 to 120 characters")
    if not valid_email(email):
        raise ValueError("Enter a valid email address")
    row = conn.execute(
        "insert into pipeline.admin_accounts(name, email, receives_alerts) values (%s,%s,%s) "
        "on conflict (lower(email)) do nothing "
        "returning id, name, email, receives_alerts, created_at",
        (name, email, receives_alerts),
    ).fetchone()
    if row is None:
        raise LookupError("An administrator with this email already exists")
    return row


def update_admin(conn, admin_id, changes: dict) -> dict | None:
    fields = {}
    if changes.get("name") is not None:
        name = changes["name"].strip()
        if not 1 <= len(name) <= 120:
            raise ValueError("Name must contain 1 to 120 characters")
        fields["name"] = name
    if changes.get("email") is not None:
        email = changes["email"].strip()
        if not valid_email(email):
            raise ValueError("Enter a valid email address")
        fields["email"] = email
    if changes.get("receives_alerts") is not None:
        fields["receives_alerts"] = bool(changes["receives_alerts"])
    if not fields:
        return conn.execute(
            "select id, name, email, receives_alerts, created_at "
            "from pipeline.admin_accounts where id=%s",
            (admin_id,),
        ).fetchone()
    assignments = ", ".join(f"{column}=%s" for column in fields)  # fixed column names only
    try:
        return conn.execute(
            f"update pipeline.admin_accounts set {assignments} where id=%s "
            "returning id, name, email, receives_alerts, created_at",
            (*fields.values(), admin_id),
        ).fetchone()
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise LookupError("An administrator with this email already exists") from None
        raise


def delete_admin(conn, admin_id) -> bool:
    return conn.execute("delete from pipeline.admin_accounts where id=%s", (admin_id,)).rowcount > 0


# ---------------------------------------------------------------- sending

SENDER_FALLBACK_NAME = "SATIM Monitor"


def sender_identity(settings) -> tuple[str, str]:
    """(display name, address) from ALERT_SENDER.

    Accepts ``Name <address>``, a bare address, and the common slip ``Name address`` (no
    angle brackets), which would otherwise produce a malformed From header. Falls back to
    the SMTP login, which providers such as Gmail require as the sending address anyway.
    """
    raw = (settings.alert_sender or "").strip()
    name, address = parseaddr(raw)
    if not valid_email(address):
        match = re.search(r"([^\s<>\"',;]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63})\s*>?\s*$", raw)
        if match:
            address = match.group(1)
            name = raw[: match.start()].strip().strip("<\"' ")
        else:
            address = ""
    if not valid_email(address) and valid_email(settings.smtp_username):
        address = settings.smtp_username
    return (name or SENDER_FALLBACK_NAME), address


def build_message(settings, recipients: list[str], subject: str, text: str, html: str):
    name, address = sender_identity(settings)
    if not address:
        raise AlertError("ALERT_SENDER must contain a valid sender email address")
    domain = address.rsplit("@", 1)[-1]
    message = EmailMessage()
    message["From"] = formataddr((name, address))
    message["To"] = ", ".join(recipients)
    message["Reply-To"] = formataddr((name, address))
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=domain)
    # Mark the message as machine-generated (RFC 3834): mail filters treat honest automated
    # notifications better, and auto-replies (out of office) are not sent back.
    message["Auto-Submitted"] = "auto-generated"
    message["X-Auto-Response-Suppress"] = "All"
    message["Content-Language"] = "en"
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    return message


def send(settings, recipients: list[str], subject: str, text: str, html: str) -> None:
    """Send one message to the recipients. Raises AlertError without server details."""
    if not mail_configured(settings):
        raise AlertError("Email delivery is not configured (SMTP_HOST is empty)")
    message = build_message(settings, recipients, subject, text, html)
    try:
        if settings.smtp_security == "ssl":
            client = smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=20,
                context=ssl.create_default_context(),
            )
        else:
            client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
        with client:
            if settings.smtp_security == "starttls":
                client.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                client.login(settings.smtp_username, settings.smtp_password)
            client.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise AlertError("The mail server rejected the SMTP username or password") from None
    except smtplib.SMTPSenderRefused:
        raise AlertError("The mail server refused the sender address (ALERT_SENDER)") from None
    except smtplib.SMTPRecipientsRefused:
        raise AlertError("The mail server refused the recipient address") from None
    except smtplib.SMTPServerDisconnected:
        raise AlertError(
            "The mail server closed the connection; check SMTP_USERNAME and SMTP_PASSWORD"
        ) from None
    except (smtplib.SMTPException, OSError) as exc:
        raise AlertError(f"The mail server could not be reached ({type(exc).__name__})") from None


# ---------------------------------------------------------------- message content

INK, MUTED, LINE, TILE = "#111111", "#5f5f5f", "#e7e7e4", "#f4f4f2"
RED, RED_TINT, GREEN = "#b3121a", "#fbe7e8", "#2f9e0f"
FONT = "Montserrat, 'Segoe UI', Helvetica, Arial, sans-serif"


def day_text(value) -> str:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day:%a} {day.day} {day:%b %Y}"


def period_text(start, end) -> str:
    return day_text(start) if str(start) == str(end) else f"{day_text(start)} – {day_text(end)}"


def short_day(value) -> str:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day.day} {day:%b}"


def kind_of(payload: dict) -> str:
    return ANOMALY_TYPE_LABEL.get(payload.get("anomaly_type"), "Unusual activity")


def number(value) -> str:
    """Observed/usual values: rates as percentages, counts and amounts with separators."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return str(value)
    if 0 < abs(n) < 1:
        return f"{n:.1%}"
    return f"{n:,.0f}" if n == int(n) or abs(n) >= 100 else f"{n:,.2f}"


def button(href: str, label: str) -> str:
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" style="margin:22px 0 6px">'
        f'<tr><td style="background:{RED};border-radius:10px">'
        f'<a href="{escape(href)}" style="display:inline-block;padding:12px 20px;'
        f"font-family:{FONT};font-size:14px;font-weight:700;color:#ffffff;"
        f'text-decoration:none">{escape(label)}</a></td></tr></table>'
    )


def facts_table(rows: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<tr><td style="padding:9px 0;border-top:1px solid {LINE};font-size:13px;'
        f'color:{MUTED};width:42%">{escape(label)}</td>'
        f'<td style="padding:9px 0;border-top:1px solid {LINE};font-size:13px;'
        f'font-weight:600;color:{INK}">{escape(value)}</td></tr>'
        for label, value in rows
    )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border-collapse:collapse;margin:4px 0 2px">{cells}</table>'
    )


def section(title: str, html_body: str) -> str:
    return (
        f'<h2 style="margin:22px 0 6px;font-size:12px;letter-spacing:.06em;'
        f'text-transform:uppercase;color:{MUTED}">{escape(title)}</h2>{html_body}'
    )


def paragraph(text: str) -> str:
    return f'<p style="margin:0;font-size:14px;line-height:1.55;color:{INK}">{escape(text)}</p>'


def document(settings, *, preheader: str, label: str, accent: str, title: str, body: str) -> str:
    """A complete, table-based HTML email (renders in Gmail, Outlook and mobile clients)."""
    console = escape(settings.console_url.rstrip("/"))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(title)}</title></head>
<body style="margin:0;padding:0;background:{TILE}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{TILE}">
<tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="max-width:600px;font-family:{FONT};color:{INK}">
<tr><td style="padding:0 4px 14px">
 <table role="presentation" cellpadding="0" cellspacing="0"><tr>
 <td style="width:26px;height:26px;background:{RED};border-radius:7px;text-align:center;
  font-size:14px;font-weight:700;color:#ffffff">S</td>
 <td style="padding-left:10px;font-size:14px;font-weight:700">SATIM Monitor
  <span style="font-weight:400;color:{MUTED}">&nbsp;·&nbsp;Payment anomaly intelligence</span>
 </td></tr></table>
</td></tr>
<tr><td style="background:#ffffff;border-radius:16px;border-top:5px solid {accent};
 padding:26px 28px 24px">
 <span style="display:inline-block;padding:4px 10px;border-radius:999px;background:
 {RED_TINT if accent == RED else "#e8f5e2"};color:{accent};font-size:11px;font-weight:700;
 letter-spacing:.05em">{escape(label)}</span>
 <h1 style="margin:14px 0 4px;font-size:21px;line-height:1.3">{escape(title)}</h1>
 {body}
</td></tr>
<tr><td style="padding:16px 6px 0;font-size:11px;line-height:1.6;color:{MUTED}">
 You receive this email because you are an administrator of SATIM Monitor with critical
 alerts turned on. Only critical anomalies are emailed, each one once. To change who
 receives alerts, open <a href="{console}/alerts" style="color:{MUTED}">Alerts</a> in
 the console.<br>This message contains merchant-level information only. Internal use.
</td></tr>
</table></td></tr></table></body></html>"""


def footer_text(settings) -> str:
    return (
        "\n--\nSATIM Monitor · Payment anomaly intelligence\n"
        "You receive this email because you are an administrator with critical alerts "
        "turned on. Only critical anomalies are emailed, each one once.\n"
        f"Manage alerts: {settings.console_url.rstrip('/')}/alerts\n"
    )


def test_message(settings, admin: dict) -> tuple[str, str, str]:
    sender = sender_identity(settings)[1] or "the SATIM Monitor address"
    subject = "SATIM Monitor: email alerts are set up"
    text = (
        f"Hello {admin['name']},\n\n"
        "This confirms that SATIM Monitor can reach you at this address.\n\n"
        "From now on you will receive an email as soon as the detection engine finds a "
        "critical anomaly that needs to be handled. Lower-priority anomalies stay in the "
        "console and are not emailed.\n\n"
        f"So that alerts never land in spam, add {sender} to your contacts now "
        "(and if this message is in Spam, mark it as Not spam).\n\n"
        f"Open the console: {settings.console_url}\n" + footer_text(settings)
    )
    body = (
        paragraph(f"Hello {admin['name']},")
        + '<div style="height:10px"></div>'
        + paragraph("This confirms that SATIM Monitor can reach you at this address.")
        + '<div style="height:10px"></div>'
        + paragraph(
            "From now on you will receive an email as soon as the detection engine finds a "
            "critical anomaly that needs to be handled. Lower-priority anomalies stay in the "
            "console and are not emailed."
        )
        + '<div style="height:10px"></div>'
        + paragraph(
            f"So that alerts never land in spam, add {sender} to your contacts now "
            "(and if this message is in Spam, mark it as Not spam)."
        )
        + button(settings.console_url, "Open the console")
    )
    html = document(
        settings,
        preheader="SATIM Monitor can reach you: critical anomaly alerts will arrive here.",
        label="ALERTS ACTIVE",
        accent=GREEN,
        title="Email alerts are set up",
        body=body,
    )
    return subject, text, html


def episode_message(settings, episode: dict) -> tuple[str, str, str]:
    p, e = episode["payload"], episode["explanation"] or {}
    kind = kind_of(p)
    merchant = p["merchant_id"]
    period = period_text(episode["start_date"], episode["end_date"])
    link = f"{settings.console_url.rstrip('/')}/anomalies/{p['id']}"
    rows = [("Merchant", merchant)]
    if p.get("merchant_category"):
        rows.append(("Category", p["merchant_category"]))
    rows += [("Anomaly", kind), ("Period", period)]
    if e.get("affected_indicator") and e.get("observed_value") is not None:
        rows.append(
            (
                e["affected_indicator"],
                f"{number(e['observed_value'])} (usual {number(e.get('reference_value'))})",
            )
        )
    if e.get("estimated_impact_dzd"):
        rows.append(("Estimated impact", f"{float(e['estimated_impact_dzd']):,.0f} DZD"))
    rows.append(("Engine score", f"{float(episode['score']) * 100:.0f} / 100"))
    explanation = e.get("explanation") or "The detection engine flagged this activity as critical."
    action = e.get("recommended_action")
    subject = f"Critical anomaly: {kind} at {merchant} ({short_day(episode['start_date'])})"
    lead = f"{kind} detected at {merchant}. It is rated critical and needs attention now."
    text = "\n".join(
        [
            "Critical anomaly — needs to be handled as soon as possible",
            "",
            lead,
            "",
            *(f"{label}: {value}" for label, value in rows),
            "",
            "What happened",
            explanation,
            *(["", "Recommended action", action] if action else []),
            "",
            f"Review the anomaly: {link}",
        ]
    ) + footer_text(settings)
    body = (
        f'<p style="margin:0 0 14px;font-size:14px;line-height:1.55;color:{MUTED}">'
        f"{escape(lead)}</p>"
        + facts_table(rows)
        + section("What happened", paragraph(explanation))
        + (section("Recommended action", paragraph(action)) if action else "")
        + button(link, "Review the anomaly")
    )
    html = document(
        settings,
        preheader=f"{merchant} · {period} · {explanation[:110]}",
        label="CRITICAL ANOMALY",
        accent=RED,
        title=f"{kind} at {merchant}",
        body=body,
    )
    return subject, text, html


DIGEST_ROWS = 20


def digest_message(settings, episodes: list[dict]) -> tuple[str, str, str]:
    """One summary email for several critical episodes found in the same detection cycle."""
    console = settings.console_url.rstrip("/")
    ranked = sorted(episodes, key=lambda e: float(e["score"]), reverse=True)
    merchants = sorted({e["merchant_id"] for e in episodes})
    kinds: dict[str, int] = {}
    for e in episodes:
        kinds[kind_of(e["payload"])] = kinds.get(kind_of(e["payload"]), 0) + 1
    summary = ", ".join(
        f"{n} × {kind.lower()}" for kind, n in sorted(kinds.items(), key=lambda kv: -kv[1])
    )
    plural = "s" if len(merchants) != 1 else ""
    subject = f"{len(episodes)} critical anomalies across {len(merchants)} merchant{plural}"
    lead = (
        f"The detection engine found {len(episodes)} critical anomalies at the same time "
        f"({summary}). Anomalies hitting many merchants together often share a network-side "
        "cause."
    )
    shown, hidden = ranked[:DIGEST_ROWS], len(ranked) - DIGEST_ROWS
    list_link = f"{console}/anomalies?criticality=critical"
    text = "\n".join(
        [
            "Critical anomalies — need to be handled as soon as possible",
            "",
            lead,
            "",
            *(
                f"- {e['merchant_id']}: {kind_of(e['payload'])}, "
                f"{period_text(e['start_date'], e['end_date'])}, score "
                f"{float(e['score']) * 100:.0f}/100 — {console}/anomalies/{e['payload']['id']}"
                for e in shown
            ),
            *([f"- and {hidden} more"] if hidden > 0 else []),
            "",
            f"Review all critical anomalies: {list_link}",
        ]
    ) + footer_text(settings)
    head = "".join(
        f'<td style="padding:0 6px 8px 0;font-size:11px;font-weight:700;color:{MUTED};'
        f'text-align:{align}">{label}</td>'
        for label, align in (
            ("MERCHANT", "left"),
            ("ANOMALY", "left"),
            ("PERIOD", "left"),
            ("SCORE", "right"),
        )
    )
    rows = "".join(
        f'<tr><td style="padding:9px 6px 9px 0;border-top:1px solid {LINE};font-size:13px;'
        f'font-weight:700"><a href="{escape(console)}/anomalies/{escape(e["payload"]["id"])}" '
        f'style="color:{INK}">{escape(e["merchant_id"])}</a></td>'
        f'<td style="padding:9px 6px;border-top:1px solid {LINE};font-size:13px">'
        f"{escape(kind_of(e['payload']))}</td>"
        f'<td style="padding:9px 6px;border-top:1px solid {LINE};font-size:13px;color:{MUTED}">'
        f"{escape(short_day(e['start_date']))}"
        + (
            f" – {escape(short_day(e['end_date']))}"
            if str(e["start_date"]) != str(e["end_date"])
            else ""
        )
        + f'</td><td style="padding:9px 0;border-top:1px solid {LINE};font-size:13px;'
        f'font-weight:700;text-align:right">{float(e["score"]) * 100:.0f}</td></tr>'
        for e in shown
    )
    more = (
        f'<p style="margin:10px 0 0;font-size:13px;color:{MUTED}">and {hidden} more in the '
        "console.</p>"
        if hidden > 0
        else ""
    )
    body = (
        f'<p style="margin:0 0 16px;font-size:14px;line-height:1.55;color:{MUTED}">'
        f"{escape(lead)}</p>"
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border-collapse:collapse"><tr>{head}</tr>{rows}</table>{more}'
        + button(list_link, "Review critical anomalies")
    )
    html = document(
        settings,
        preheader=f"{summary} — {len(merchants)} merchant{plural} affected.",
        label="CRITICAL ANOMALIES",
        accent=RED,
        title=f"{len(episodes)} critical anomalies need attention",
        body=body,
    )
    return subject, text, html


# ---------------------------------------------------------------- dispatch


def alert_key(version: str, episode: dict) -> str:
    p = episode["payload"]
    signal = p.get("engine_signal") or p.get("anomaly_type")
    return f"{version}:{episode['merchant_id']}:{episode['start_date']}:{signal}"


def critical_episodes(conn, version: str, lookback_days: int) -> list[dict]:
    run = conn.execute(
        "select id, cutoff from pipeline.detection_runs where version=%s and state='completed' "
        "order by completed_at desc, id desc limit 1",
        (version,),
    ).fetchone()
    if run is None:
        return []
    since: date = run["cutoff"] - timedelta(days=lookback_days)
    return conn.execute(
        "select id, run_id, merchant_id, start_date, end_date, score, payload, explanation "
        "from pipeline.detection_episodes where run_id=%s "
        "and payload->>'criticality'='critical' and end_date>=%s "
        "order by score desc, start_date, id",
        (run["id"], since),
    ).fetchall()


def dispatch(settings, store, *, sender=send) -> dict:
    """Email administrators about new critical episodes; returns counts for logging."""
    counts = {"sent": 0, "failed": 0, "pending": 0}
    if not settings.alerts_enabled:
        return counts | {"state": "disabled"}
    with store.connection() as conn:
        recipients = [a["email"] for a in admins(conn, receiving_only=True)]
        episodes = critical_episodes(conn, settings.version, settings.alert_lookback_days)
        done = {
            row["alert_key"]: row
            for row in conn.execute(
                "select alert_key, state, attempts from pipeline.alert_notifications "
                "where alert_key = any(%s)",
                ([alert_key(settings.version, e) for e in episodes],),
            ).fetchall()
        }
    todo = []
    for episode in episodes:
        previous = done.get(alert_key(settings.version, episode))
        if previous and (previous["state"] == "sent" or previous["attempts"] >= MAX_ATTEMPTS):
            continue
        todo.append(episode)
    counts["pending"] = len(todo)
    # Nothing is recorded until someone can actually be told, so alerts wait for an
    # administrator (or for SMTP configuration) instead of being silently dropped.
    if not todo:
        return counts | {"state": "idle"}
    if not recipients:
        return counts | {"state": "no_recipients"}
    if not mail_configured(settings):
        return counts | {"state": "mail_not_configured"}
    # One detailed email for a single episode; one summary email when several arrive together
    # (e.g. a network-wide incident), so administrators are not flooded.
    message = (
        episode_message(settings, todo[0]) if len(todo) == 1 else digest_message(settings, todo)
    )
    # One message per administrator: nobody sees the others' addresses, and single-recipient
    # notifications are treated better by spam filters than one message to a list.
    delivered, failure = 0, None
    for recipient in recipients:
        try:
            sender(settings, [recipient], *message)
            delivered += 1
        except AlertError as exc:
            failure = str(exc)
    state = "sent" if delivered else "failed"
    error = (
        None
        if failure is None
        else failure
        if not delivered
        else f"{len(recipients) - delivered} of {len(recipients)} recipients failed: {failure}"
    )
    counts["sent" if delivered else "failed"] = len(todo)
    with store.connection() as conn, conn.cursor() as cur:
        cur.executemany(
            "insert into pipeline.alert_notifications as n (alert_key, episode_id, run_id, "
            "merchant_id, start_date, end_date, anomaly_type, score, state, recipients, "
            "attempts, error, sent_at) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s,"
            "case when %s then now() end) "
            "on conflict (alert_key) do update set episode_id=excluded.episode_id, "
            "run_id=excluded.run_id, end_date=excluded.end_date, score=excluded.score, "
            "state=excluded.state, recipients=excluded.recipients, "
            "attempts=n.attempts+1, error=excluded.error, sent_at=excluded.sent_at, "
            "updated_at=now()",
            [
                (
                    alert_key(settings.version, episode),
                    episode["id"],
                    episode["run_id"],
                    episode["merchant_id"],
                    episode["start_date"],
                    episode["end_date"],
                    episode["payload"].get("anomaly_type", "ATYPICAL_SURGE"),
                    episode["score"],
                    state,
                    delivered,
                    error,
                    state == "sent",
                )
                for episode in todo
            ],
        )
    return counts | {"state": "dispatched"}


def recent(conn, limit: int = 20) -> list[dict]:
    return conn.execute(
        "select alert_key, episode_id, merchant_id, start_date, end_date, anomaly_type, score, "
        "state, recipients, attempts, error, sent_at, updated_at "
        "from pipeline.alert_notifications order by updated_at desc limit %s",
        (limit,),
    ).fetchall()
