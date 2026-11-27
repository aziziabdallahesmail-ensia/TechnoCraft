"""E3 — What First: incident grouping and strict priority ranking.

* Anomalous merchant-days that share a confirmed network root cause (same
  channel, same hours, same day) are merged into ONE incident; every other
  episode becomes its own merchant incident.
* Each incident gets a priority score from four explicit, documented components
  and a strict rank 1..N (deterministic tie-break).
* `as_of` replays the queue at any date using only data up to that date:
  incidents appear, escalate, recover and resolve dynamically. Operator actions
  live in a separate table and never modify raw data.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .. import config

# B1 hook: business weights of the priority formula
PRIORITY_WEIGHTS = dict(impact=0.35, urgency=0.25, confidence=0.20, breadth=0.10, actionability=0.10)
ACTIONABILITY = {"INTERRUPTION": 1.0, "SPIKE_DECLINED": 0.95, "DROP_VOLUME": 0.85, "SPIKE_CANCELLED": 0.8,
                 "SURGE_VOLUME": 0.6, "SPIKE_AMOUNT": 0.55, "DRIFT_DOWN": 0.6, "SPIKE_REFUNDED": 0.6,
                 "CHANNEL_SHIFT": 0.5, "ATYPICAL": 0.4}
FIRST_STEPS = {
    "SYSTEMIC": ["Open a bridge with the gateway / authorisation team for the affected channel.",
                 "Check authorisation response codes for the incident window.",
                 "Notify acquiring banks of impacted merchants with the incident reference.",
                 "Monitor recovery hour by hour; close when the channel's rejection rate is back to baseline."],
    "INTERRUPTION": ["Call the merchant: planned closure or technical outage?", "Check terminal heartbeat / last connection.",
                     "If technical: open a ticket with terminal ops and follow up daily."],
    "DROP_VOLUME": ["Check which channel lost traffic (merchant detail > channel mix).", "Contact the merchant if the drop persists tomorrow."],
    "SPIKE_DECLINED": ["Inspect rejection hours and channel.", "Check authorisation responses with the gateway team.",
                       "Escalate to the acquiring bank if the merchant-specific rejection persists."],
    "SURGE_VOLUME": ["Confirm the cause with the merchant (promotion, event).", "Check cancellation rate and capacity."],
    "SPIKE_AMOUNT": ["Confirm expected high-value orders with the merchant.", "Watch the next days' ticket size."],
    "SPIKE_CANCELLED": ["Check checkout / terminal time-outs.", "Contact the merchant."],
    "DRIFT_DOWN": ["Schedule a merchant review (relationship manager)."],
}


def build_incidents(daily: pd.DataFrame, facts: dict, systemic: list[dict], as_of: pd.Timestamp | None = None) -> list[dict]:
    as_of = as_of or daily.date.max()
    d = daily[(daily.date <= as_of)]
    flagged = d[d.is_anomaly == 1]
    sys_by_id = {s["incident_id"]: s for s in systemic if s["kind"] == "CHANNEL_REJECTIONS"}
    incidents = []
    used = set()

    # ---- systemic incidents
    for iid, s in sys_by_id.items():
        day = pd.Timestamp(s["date"])
        if day > as_of:
            continue
        rows = flagged[(flagged.incident_id == iid)]
        if rows.empty:
            continue
        used.update(zip(rows.merchant_id, rows.date))
        impact = float(sum(facts.get((r.merchant_id, r.date_str), {}).get("impact_dzd", 0) for r in rows.itertuples()))
        incidents.append(dict(
            incident_id=iid, scope="Network", signal="SPIKE_DECLINED", title=f"{s['channel']} rejections across {len(rows)} merchants",
            merchants=sorted(rows.merchant_id.unique().tolist()), n_merchants=int(rows.merchant_id.nunique()),
            start=s["date"], end=s["date"], days=1, peak_score=float(rows.anomaly_score.max()),
            mean_evidence=float(rows.evidence.mean()), impact_dzd=impact,
            owner="Gateway & Authorization Ops", channel=s["channel"],
            window=f"{s['hour_start']:02d}:00–{s['hour_end']:02d}:59",
            root_cause=s["root_cause_hypothesis"], first_steps=FIRST_STEPS["SYSTEMIC"],
            episodes=sorted(rows.episode_id.dropna().unique().tolist()), systemic=True))

    # ---- merchant incidents (one per episode, minus systemic days)
    for ep, rows in flagged.groupby("episode_id"):
        rows = rows[[(m, dt) not in used for m, dt in zip(rows.merchant_id, rows.date)]]
        if rows.empty:
            continue
        sig = rows.loc[rows.evidence.idxmax(), "signal"]
        m = rows.merchant_id.iloc[0]
        impact = float(sum(facts.get((r.merchant_id, r.date_str), {}).get("impact_dzd", 0) for r in rows.itertuples()))
        incidents.append(dict(
            incident_id=f"INC-{ep[3:]}", scope="Merchant", signal=sig,
            title=f"{config.SIGNALS.get(sig, (sig,))[0]} — {m}", merchants=[m], n_merchants=1,
            start=rows.date_str.min(), end=rows.date_str.max(), days=int(len(rows)),
            peak_score=float(rows.anomaly_score.max()), mean_evidence=float(rows.evidence.mean()), impact_dzd=impact,
            owner=config.SIGNALS.get(sig, ("", "", "Monitoring Analyst"))[2], channel=None, window=None,
            root_cause=None, first_steps=FIRST_STEPS.get(sig, ["Review merchant detail."]), episodes=[ep], systemic=False,
            category=rows.merchant_category.iloc[0]))

    # ---- status (recovery dynamics) & priority
    for inc in incidents:
        end = pd.Timestamp(inc["end"])
        lag = (as_of - end).days
        if lag == 0:
            status = "Ongoing"
        elif lag <= 2:
            status = "Recovering"
        else:
            status = "Resolved"
        inc["status"] = status
        inc["days_since_end"] = int(lag)
        urgency = {"Ongoing": 1.0, "Recovering": 0.5, "Resolved": 0.1}[status] * min(1.0, 0.6 + 0.1 * inc["days"])
        impact_n = min(1.0, math.log10(1 + inc["impact_dzd"]) / 7)  # 10M DZD -> 1.0
        conf = 1 - 10 ** (-min(inc["mean_evidence"], 10) / 2)
        breadth = min(1.0, inc["n_merchants"] / 10)
        act = ACTIONABILITY.get(inc["signal"], 0.5)
        comps = dict(impact=impact_n, urgency=urgency, confidence=conf, breadth=breadth, actionability=act)
        inc["priority_components"] = {k: round(v, 3) for k, v in comps.items()}
        inc["priority_score"] = round(100 * sum(PRIORITY_WEIGHTS[k] * v for k, v in comps.items()), 2)
    incidents.sort(key=lambda x: (-x["priority_score"], -x["impact_dzd"], x["incident_id"]))
    for i, inc in enumerate(incidents, 1):
        inc["rank"] = i
    return incidents
