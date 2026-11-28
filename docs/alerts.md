# Critical-anomaly email alerts

Administrators receive an email as soon as the detection engine finds a **critical**
anomaly episode. Lower criticalities never trigger an email.

## Administrators

Create them on the **Alerts** page (Platform section of the console) or from the command line:

```bash
# Docker
docker compose exec backend uv run --frozen --no-dev --no-sync \
  technocraft create-admin --name "Amina Benali" --email amina@example.dz --test
# Host (from backend/)
uv run technocraft create-admin --name "Amina Benali" --email amina@example.dz --test
```

Emails are unique (case-insensitive). Each administrator can turn alerts on or off, and the
page can send a test email. Administrator emails live in `pipeline.admin_accounts`, which the
dashboard assistant's restricted database login cannot read.

## When an email is sent

The detection worker calls `alerts.dispatch` after every cycle (`DETECTION_INTERVAL_SECONDS`):

- only episodes with `criticality = critical` in the latest completed run;
- only episodes still recent: ending within `ALERT_LOOKBACK_DAYS` (default 2) of the run's
  cutoff, so enabling alerts never emails the historical backlog;
- each episode once, keyed by version, merchant, first day and engine signal, so re-runs and
  episodes that grow longer are not emailed again (`pipeline.alert_notifications`);
- one detailed email for a single new episode, one summary email when several arrive in the
  same cycle (for example a network-wide incident);
- alerts wait, unrecorded, while there is no recipient or SMTP is not configured; failed
  deliveries are retried on later cycles, up to 5 attempts.

Mail errors are logged without server output and never interrupt detection. Emails are
merchant-level and never contain card identifiers.

## Mail server

| Variable | Default (Docker) | Meaning |
| --- | --- | --- |
| `ALERTS_ENABLED` | `true` | Master switch |
| `SMTP_HOST` / `SMTP_PORT` | `mailpit` / `1025` | Empty host = delivery not configured |
| `SMTP_SECURITY` | `none` | `starttls`, `ssl` or `none` |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | empty | Login, when the server needs one |
| `ALERT_SENDER` | `SATIM Monitor <alerts@satim.local>` | From address |
| `CONSOLE_URL` | `http://127.0.0.1:8080` | Base of the links in emails |
| `ALERT_LOOKBACK_DAYS` | `2` | 0–30 |

Locally, Docker delivers everything to **Mailpit**, a mail catcher: open
<http://127.0.0.1:8025> to read the emails; nothing reaches real mailboxes. For production,
set the `SMTP_*` variables in `.env` to the organisation's mail server.
