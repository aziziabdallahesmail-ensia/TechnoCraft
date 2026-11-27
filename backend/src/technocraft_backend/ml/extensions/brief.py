"""E4 — Grounded merchant-health brief for acquiring banks.

A one-page brief generated only from computed platform metrics: activity
trend, rejection quality, operational episodes with their explanations,
network incidents the merchant was caught in, 7-day outlook. No card data,
no free text: every sentence is a template filled with verified numbers.
"""
from __future__ import annotations

import pandas as pd

from .. import config


def merchant_brief(store, m: str, start: str | None = None, end: str | None = None, lang: str = "en") -> dict | None:
    if m not in store.merchants:
        return None
    end = end or store.last_date
    start = start or (pd.Timestamp(end) - pd.Timedelta(days=27)).strftime("%Y-%m-%d")
    n_days = (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
    k = store.kpis(start, end, merchant=m)
    cur, prev, delta = k["current"], k["previous"], k["delta"]
    d = store.daily[(store.daily.merchant_id == m) & (store.daily.date >= pd.Timestamp(start)) & (store.daily.date <= pd.Timestamp(end))]
    eps = []
    for ep, g in d[d.is_anomaly == 1].groupby("episode_id"):
        worst = g.loc[g.anomaly_score.idxmax()]
        f = store.r.facts.get((m, worst.date_str), {})
        eps.append(dict(episode_id=ep, start=g.date_str.min(), end=g.date_str.max(), days=len(g),
                        signal=config.SIGNALS.get(worst.signal, (worst.signal,))[0], peak_score=round(float(g.anomaly_score.max()), 1),
                        criticality=worst.criticality, impact_dzd=float(sum(store.r.facts.get((m, x), {}).get("impact_dzd", 0) for x in g.date_str)),
                        summary=f.get("text_en" if lang == "en" else "text_fr", {}).get("headline"),
                        network_incident=worst.incident_id if isinstance(worst.incident_id, str) else None))
    fc = store.forecast(m)
    health_now = float(d.health.iloc[-1]) if len(d) else None
    health_start = float(d.health.iloc[0]) if len(d) else None
    own = [e for e in eps if not e["network_incident"]]
    net = [e for e in eps if e["network_incident"]]
    rating = "Stable" if health_now and health_now >= 80 and not own else ("Under watch" if health_now and health_now >= 50 else "Action needed")

    def pct(x):
        return "n/a" if x is None else f"{x:+.0%}"

    lines = [
        f"# Merchant operational brief — {m}",
        f"*{store.cat_of[m]} · period {start} → {end} ({n_days} days) · generated from SATIM platform metrics*", "",
        f"**Overall status: {rating}** (health {health_now:.0f}/100, {'up' if health_now >= health_start else 'down'} from {health_start:.0f} at start of period).", "",
        "## Activity", "",
        f"- {cur['transactions']:,} payment attempts ({pct(delta.get('transactions'))} vs previous {n_days} days), "
        f"{cur['accepted']:,} accepted for {cur['value']:,.0f} DZD ({pct(delta.get('value'))}).",
        f"- Average accepted ticket {cur['avg_ticket']:,.0f} DZD ({pct(delta.get('avg_ticket'))}).",
        f"- Rejection rate {cur['rejection_rate']:.1%}" + (f" (previous period {prev['rejection_rate']:.1%})." if prev else "."), "",
        "## Operational episodes", "",
    ]
    if not eps:
        lines.append("- No operational anomaly detected during the period.")
    for e in eps:
        tag = f" — part of network incident {e['network_incident']} (not merchant-specific)" if e["network_incident"] else ""
        lines.append(f"- **{e['start']}{' → ' + e['end'] if e['end'] != e['start'] else ''}** · {e['signal']} · {e['criticality']} "
                     f"(score {e['peak_score']:.0f}) · est. impact {e['impact_dzd']:,.0f} DZD{tag}. {e['summary'] or ''}")
    if fc:
        pts = fc["forecast"]
        lines += ["", "## 7-day outlook", "",
                  f"- Expected {sum(p['p50'] for p in pts):,.0f} transactions between {pts[0]['date']} and {pts[-1]['date']} "
                  f"(80% range {sum(p['p10'] for p in pts):,.0f}–{sum(p['p90'] for p in pts):,.0f})."]
        al = [p for p in pts if p.get("alert")]
        if al:
            lines.append("- Look-ahead alerts: " + ", ".join(f"{p['date']} {p['alert']}" for p in al) + ".")
    lines += ["", "## Recommended follow-up", ""]
    if own:
        lines.append(f"- Review the {len(own)} merchant-specific episode(s) above with the merchant.")
    if net:
        lines.append(f"- {len(net)} episode(s) were caused by network incidents: no merchant-side action required.")
    if not eps:
        lines.append("- None — routine monitoring.")
    lines += ["", "*Figures are computed from cleaned transaction records; card data is never included in this brief.*"]
    return dict(merchant_id=m, start=start, end=end, rating=rating, health=health_now, kpis=cur, delta=delta,
                episodes=eps, markdown="\n".join(lines))
