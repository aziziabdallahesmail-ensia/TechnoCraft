"""In-memory analytical store over the pipeline results — every number the UI
shows is computed here from the cleaned transactions and the scored merchant-days."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime

import numpy as np
import pandas as pd

from . import config
from .extensions.triage import build_incidents
from .pipeline.explain import verify_facts
from .pipeline.results import Results


def _f(x, nd=2):
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return None
    return round(float(x), nd)


class Store:
    def __init__(self, results: Results | None = None):
        self.lock = threading.Lock()
        self.load(results)
        self._init_db()

    # ------------------------------------------------------------------ load
    def load(self, results: Results | None = None):
        if results is None:  # full pipeline run (needs the ML extras)
            from .pipeline.run import run_pipeline

            results = run_pipeline()
        r = results
        self.r = r
        self.tx = r.tx.assign(
            is_acc=r.tx.transaction_status.eq("Accepted"), is_dec=r.tx.transaction_status.eq("Declined"),
            acc_val=r.tx.amount.where(r.tx.transaction_status.eq("Accepted") & r.tx.amount_valid, 0.0))
        self.daily = r.daily
        self.dates = sorted(self.daily.date.dt.strftime("%Y-%m-%d").unique())
        self.last_date = self.dates[-1]
        self.merchants = sorted(self.daily.merchant_id.unique())
        self.cat_of = self.daily.groupby("merchant_id").merchant_category.first().to_dict()
        ev = config.ARTIFACT_DIR / "evaluation.json"
        self.evaluation = json.loads(ev.read_text()) if ev.exists() else None
        ho = config.ARTIFACT_DIR / "holdout_evaluation.json"
        self.holdout = json.loads(ho.read_text()) if ho.exists() else None
        self._incident_cache = {}

    def _init_db(self):
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(config.DB_PATH) as c:
            c.execute("""CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT,
                         action TEXT, assignee TEXT, note TEXT, created_at TEXT)""")

    # ------------------------------------------------------------------ filters
    def _filter_tx(self, start=None, end=None, merchant=None, channel=None, category=None, status=None):
        t = self.tx
        if start:
            t = t[t.date >= pd.Timestamp(start)]
        if end:
            t = t[t.date <= pd.Timestamp(end)]
        if merchant:
            t = t[t.merchant_id == merchant]
        if channel:
            t = t[t.payment_channel == channel]
        if category:
            t = t[t.merchant_category == category]
        if status:
            t = t[t.transaction_status == status]
        return t

    def _filter_daily(self, start=None, end=None, merchant=None, category=None):
        d = self.daily
        if start:
            d = d[d.date >= pd.Timestamp(start)]
        if end:
            d = d[d.date <= pd.Timestamp(end)]
        if merchant:
            d = d[d.merchant_id == merchant]
        if category:
            d = d[d.merchant_category == category]
        return d

    # ------------------------------------------------------------------ meta
    def meta(self):
        return dict(
            dates=self.dates, first_date=self.dates[0], last_date=self.last_date,
            train_end=self.daily[self.daily.split == "train"].date.max().strftime("%Y-%m-%d"),
            merchants=[dict(id=m, category=self.cat_of[m]) for m in self.merchants],
            channels=sorted(self.tx.payment_channel.unique().tolist()),
            categories=sorted(self.tx.merchant_category.unique().tolist()),
            statuses=sorted(self.tx.transaction_status.unique().tolist()),
            holidays={d: n for d, n in config.HOLIDAYS.items() if self.dates[0] <= d <= self.last_date},
            signals={k: dict(label=v[0], family=v[1], owner=v[2]) for k, v in config.SIGNALS.items()},
            thresholds=self.r.meta.get("thresholds"), submission=self.r.meta.get("submission"),
            criticality_bands=config.CRITICALITY_BANDS,
        )

    # ------------------------------------------------------------------ overview
    def kpis(self, start=None, end=None, channel=None, category=None, merchant=None):
        start = start or self.dates[0]
        end = end or self.last_date
        t = self._filter_tx(start, end, merchant, channel, category)
        n_days = (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
        ps, pe = pd.Timestamp(start) - pd.Timedelta(days=n_days), pd.Timestamp(start) - pd.Timedelta(days=1)
        tp = self._filter_tx(ps, pe, merchant, channel, category)

        def k(x):
            acc = x[x.transaction_status == "Accepted"]
            n = len(x)
            return dict(transactions=n, accepted=len(acc), value=float(acc.loc[acc.amount_valid, "amount"].sum()),
                        rejection_rate=float((x.transaction_status == "Declined").mean()) if n else 0.0,
                        cancel_rate=float((x.transaction_status == "Cancelled").mean()) if n else 0.0,
                        avg_ticket=float(acc.loc[acc.amount_valid, "amount"].mean()) if len(acc) else 0.0,
                        active_merchants=int(x.merchant_id.nunique()))
        cur, prev = k(t), (k(tp) if len(tp) else None)
        d = self._filter_daily(start, end, merchant, category)
        cur["anomalies"] = int(d.is_anomaly.sum())
        cur["episodes"] = int(d.episode_id.nunique())
        cur["merchants_affected"] = int(d[d.is_anomaly == 1].merchant_id.nunique())
        cur["critical"] = int((d.criticality == "Critical").sum())
        delta = {}
        if prev:
            for key in ("transactions", "value", "rejection_rate", "avg_ticket"):
                delta[key] = _f((cur[key] - prev[key]) / prev[key], 4) if prev[key] else None
        return dict(start=start, end=end, current=cur, previous=prev, delta=delta)

    def series(self, start=None, end=None, channel=None, category=None, merchant=None):
        t = self._filter_tx(start, end, merchant, channel, category)
        g = t.groupby("date")
        s = pd.DataFrame({
            "transactions": g.size(),
            "accepted": g.is_acc.sum(),
            "declined": g.is_dec.sum(),
            "value": g.acc_val.sum(),
        })
        d = self._filter_daily(start, end, merchant, category)
        dd = d.groupby("date").agg(expected=("exp_n_tx", "sum"), anomalies=("is_anomaly", "sum"),
                                   expected_value=("exp_amt_acc", "sum"), max_score=("anomaly_score", "max"))
        s = s.join(dd, how="outer").fillna(0).sort_index()
        if channel:  # expected values are merchant-level (all channels)
            s["expected"] = None
            s["expected_value"] = None
        s["rejection_rate"] = s.declined / s.transactions.replace(0, np.nan)
        out = []
        for day, r in s.iterrows():
            ds = day.strftime("%Y-%m-%d")
            out.append(dict(date=ds, transactions=int(r.transactions), accepted=int(r.accepted), declined=int(r.declined),
                            value=_f(r.value, 0), rejection_rate=_f(r.rejection_rate, 4),
                            expected=_f(r.expected, 1) if r.expected is not None else None,
                            expected_value=_f(r.expected_value, 0) if r.expected_value is not None else None,
                            anomalies=int(r.anomalies), max_score=_f(r.max_score, 1),
                            holiday=config.HOLIDAYS.get(ds)))
        return out

    def breakdown(self, dim: str, start=None, end=None, channel=None, category=None, merchant=None):
        t = self._filter_tx(start, end, merchant, channel, category)
        col = {"channel": "payment_channel", "category": "merchant_category", "status": "transaction_status",
               "merchant": "merchant_id", "hour": "hour"}[dim]
        g = t.groupby(col)
        res = pd.DataFrame({"transactions": g.size(), "declined": g.is_dec.sum(), "value": g.acc_val.sum()})
        res["rejection_rate"] = res.declined / res.transactions
        res = res.sort_values("transactions", ascending=False)
        return [dict(key=str(k), transactions=int(r.transactions), declined=int(r.declined), value=_f(r.value, 0),
                     rejection_rate=_f(r.rejection_rate, 4)) for k, r in res.iterrows()]

    def heatmap(self, start=None, end=None, category=None):
        d = self._filter_daily(start, end, category=category)
        rows = []
        for m, g in d.groupby("merchant_id"):
            rows.append(dict(merchant_id=m, category=self.cat_of[m], cells=[
                dict(date=r.date_str, score=_f(r.anomaly_score, 1), flag=int(r.is_anomaly), signal=r.signal if r.is_anomaly else None,
                     n=int(r.n_tx), exp=_f(r.exp_n_tx, 1)) for r in g.itertuples()]))
        return rows

    # ------------------------------------------------------------------ merchants
    def merchant_list(self, as_of=None):
        as_of = pd.Timestamp(as_of or self.last_date)
        d = self.daily[self.daily.date <= as_of]
        out = []
        for m, g in d.groupby("merchant_id"):
            last = g.iloc[-1]
            g14 = g.iloc[-14:]
            recent = g[g.date > as_of - pd.Timedelta(days=7)]
            out.append(dict(
                merchant_id=m, category=last.merchant_category, health=_f(last.health, 1),
                status="Anomaly" if last.is_anomaly else ("Watch" if last.anomaly_score >= config.THRESHOLD_EXTEND else "Normal"),
                last_signal=last.signal if last.is_anomaly else None, last_score=_f(last.anomaly_score, 1),
                anomaly_days_7d=int(recent.is_anomaly.sum()), anomaly_days_total=int(g.is_anomaly.sum()),
                avg_daily_tx=_f(g.n_tx.mean(), 1), rejection_rate=_f(g.n_dec.sum() / max(g.n_tx.sum(), 1), 4),
                value_total=_f(g.amt_acc.sum(), 0), onboarded=g.date.min().strftime("%Y-%m-%d"),
                is_new=bool(last.baseline_mode == "cold_start" or g.date.min() > pd.Timestamp(self.dates[0])),
                spark=[int(x) for x in g14.n_tx], spark_expected=[_f(x, 1) for x in g14.exp_n_tx]))
        return sorted(out, key=lambda x: (x["health"] if x["health"] is not None else 100))

    def merchant_detail(self, m):
        g = self.daily[self.daily.merchant_id == m]
        if g.empty:
            return None
        t = self.tx[self.tx.merchant_id == m]
        series = [dict(date=r.date_str, n_tx=int(r.n_tx), expected=_f(r.exp_n_tx, 2),
                       lower=_f(max(0.0, r.exp_n_tx - 2 * np.sqrt(r.exp_n_tx + self.r.meta["alpha"] * r.exp_n_tx ** 2)), 2),
                       upper=_f(r.exp_n_tx + 2 * np.sqrt(r.exp_n_tx + self.r.meta["alpha"] * r.exp_n_tx ** 2), 2),
                       value=_f(r.amt_acc, 0), expected_value=_f(r.exp_amt_acc, 0),
                       rejection_rate=_f(r.n_dec / max(r.n_tx, 1), 4), expected_rejection=_f(r.exp_dec_rate, 4),
                       cancel_rate=_f(r.n_can / max(r.n_tx, 1), 4), score=_f(r.anomaly_score, 1), flag=int(r.is_anomaly),
                       signal=r.signal if r.is_anomaly else None, criticality=r.criticality, health=_f(r.health, 1),
                       episode_id=r.episode_id, holiday=r.holiday if isinstance(r.holiday, str) else None,
                       split=r.split) for r in g.itertuples()]
        hourly = t.groupby([t.date.dt.strftime("%Y-%m-%d"), "hour"]).size().unstack(fill_value=0).reindex(columns=range(24), fill_value=0)
        eps = self.r.episodes[self.r.episodes.merchant_id == m].to_dict("records")
        fc = self.forecast(m)
        last = g.iloc[-1]
        return dict(
            merchant_id=m, category=self.cat_of[m], onboarded=g.date.min().strftime("%Y-%m-%d"),
            health=_f(last.health, 1), status="Anomaly" if last.is_anomaly else "Normal",
            kpis=self.kpis(merchant=m)["current"], series=series, episodes=eps,
            channels=self.breakdown("channel", merchant=m), statuses=self.breakdown("status", merchant=m),
            hourly_profile=[int(x) for x in t.groupby("hour").size().reindex(range(24), fill_value=0)],
            hourly_heatmap=dict(dates=hourly.index.tolist(), values=hourly.values.tolist()),
            forecast=fc, baseline_mode=last.baseline_mode,
        )

    # ------------------------------------------------------------------ anomalies
    def anomalies(self, start=None, end=None, merchant=None, category=None, signal=None, criticality=None,
                  min_score=None, split=None, include_watch=False):
        d = self._filter_daily(start, end, merchant, category)
        d = d[(d.is_anomaly == 1) | (include_watch & (d.anomaly_score >= config.THRESHOLD_EXTEND))]
        if signal:
            d = d[d.signal == signal]
        if criticality:
            d = d[d.criticality == criticality]
        if min_score is not None:
            d = d[d.anomaly_score >= float(min_score)]
        if split:
            d = d[d.split == split]
        out = []
        for r in d.sort_values(["anomaly_score", "date"], ascending=[False, False]).itertuples():
            f = self.r.facts.get((r.merchant_id, r.date_str), {})
            out.append(dict(merchant_id=r.merchant_id, category=r.merchant_category, date=r.date_str,
                            signal=r.signal, signal_label=config.SIGNALS.get(r.signal, (r.signal,))[0],
                            score=_f(r.anomaly_score, 1), criticality=r.criticality, episode_id=r.episode_id,
                            incident_id=r.incident_id if isinstance(r.incident_id, str) else None,
                            observed=f.get("observed"), expected=f.get("expected"), indicator=f.get("indicator_en"),
                            indicator_kind=f.get("indicator_kind"), impact_dzd=f.get("impact_dzd"),
                            headline=f.get("text_en", {}).get("headline"), owner=f.get("owner"),
                            flagged=bool(r.is_anomaly), split=r.split))
        return out

    def explanation(self, m, date):
        f = self.r.facts.get((m, date))
        if f is None:
            row = self.daily[(self.daily.merchant_id == m) & (self.daily.date_str == date)]
            if row.empty:
                return None
            from .pipeline.explain import build_facts, render
            r = row.iloc[0]
            day_tx = self.tx[(self.tx.merchant_id == m) & (self.tx.date == pd.Timestamp(date))]
            f = build_facts(r, day_tx, None, None)
            f["text_en"], f["text_fr"] = render(f, "en"), render(f, "fr")
            f["flagged"] = False
            # neutral wording: a day that was not flagged must not read like an alert
            f["text_en"]["headline"] = (f"{m} on {f['weekday_en']} {date}: {f['n_tx']} transactions (about {r.exp_n_tx:.0f} expected), "
                                        f"rejection rate {r.n_dec / max(r.n_tx, 1):.0%} — not flagged, within its normal range.")
            f["text_fr"]["headline"] = (f"{m} le {f['weekday_fr']} {date} : {f['n_tx']} transactions (environ {r.exp_n_tx:.0f} attendues), "
                                        f"taux de rejet {r.n_dec / max(r.n_tx, 1):.0%} — non signalé, dans sa plage normale.")
        else:
            f = dict(f, flagged=True)
        row = self.daily[(self.daily.merchant_id == m) & (self.daily.date_str == date)].iloc[0]
        hours = self.tx[(self.tx.merchant_id == m) & (self.tx.date == pd.Timestamp(date))]
        hp = hours.groupby(["hour", "transaction_status"]).size().unstack(fill_value=0).reindex(range(24), fill_value=0)
        # typical hourly profile (normal days)
        normal = self.daily[(self.daily.merchant_id == m) & (self.daily.is_anomaly == 0) & (self.daily.date < pd.Timestamp(date))].date
        th = self.tx[(self.tx.merchant_id == m) & (self.tx.date.isin(normal))]
        typical = (th.groupby("hour").size().reindex(range(24), fill_value=0) / max(len(normal), 1)).round(2).tolist()
        window = self.daily[(self.daily.merchant_id == m) & (self.daily.date >= pd.Timestamp(date) - pd.Timedelta(days=21))
                            & (self.daily.date <= pd.Timestamp(date) + pd.Timedelta(days=7))]
        evid = {c: _f(getattr(row, c), 2) for c in ["e_drop", "e_surge", "e_amount", "e_dec", "e_can", "e_ref", "e_channel",
                                                     "e_drift", "w_drop", "w_surge", "w_dec", "w_amount", "e_sys", "e_iforest", "e_deep",
                                                     "deep_consensus"]}
        from .pipeline.xai import explain_day
        mrows = self.daily[self.daily.merchant_id == m]
        xai = explain_day(row, mrows, self.r.models.get("alpha", self.r.meta.get("alpha")), self.r.models.get("if_explainer"))
        return dict(facts=f, verification=verify_facts(f, self.tx), evidence=evid, xai=xai,
                    hourly=dict(hours=list(range(24)), by_status={c: hp[c].astype(int).tolist() for c in hp.columns}, typical=typical),
                    context_series=[dict(date=r.date_str, n_tx=int(r.n_tx), expected=_f(r.exp_n_tx, 1), score=_f(r.anomaly_score, 1),
                                         flag=int(r.is_anomaly), value=_f(r.amt_acc, 0), expected_value=_f(r.exp_amt_acc, 0),
                                         rejection_rate=_f(r.n_dec / max(r.n_tx, 1), 3)) for r in window.itertuples()])

    # ------------------------------------------------------------------ transactions (privacy-safe)
    def transactions(self, page=1, size=50, sort="ts", desc=True, **filters):
        t = self._filter_tx(**filters)
        t = t.sort_values(sort, ascending=not desc)
        total = len(t)
        p = t.iloc[(page - 1) * size: page * size]
        rows = [dict(tx_id=r.tx_id, timestamp=r.ts.strftime("%Y-%m-%d %H:%M:%S"), merchant_id=r.merchant_id,
                     category=r.merchant_category, channel=r.payment_channel, status=r.transaction_status,
                     amount=_f(r.amount, 2), card_ref=r.card_token,
                     quality=("amount missing" if pd.isna(r.amount) else "sign corrected" if r.amount_sign_fixed else None))
                for r in p.itertuples()]
        return dict(total=total, page=page, size=size, rows=rows)

    # ------------------------------------------------------------------ extensions
    def incidents(self, as_of=None):
        key = as_of or self.last_date
        if key not in self._incident_cache:
            self._incident_cache[key] = build_incidents(self.daily, self.r.facts, self.r.systemic, pd.Timestamp(key))
        incs = self._incident_cache[key]
        acts = self.actions()
        for i in incs:
            i["actions"] = [a for a in acts if a["incident_id"] == i["incident_id"]]
            i["acknowledged"] = any(a["action"] in ("ack", "assign") for a in i["actions"])
        return incs

    def add_action(self, incident_id, action, assignee=None, note=None):
        with self.lock, sqlite3.connect(config.DB_PATH) as c:
            c.execute("INSERT INTO actions (incident_id, action, assignee, note, created_at) VALUES (?,?,?,?,?)",
                      (incident_id, action, assignee, note, datetime.now().isoformat(timespec="seconds")))
        return self.actions(incident_id)

    def actions(self, incident_id=None):
        with sqlite3.connect(config.DB_PATH) as c:
            q = "SELECT id, incident_id, action, assignee, note, created_at FROM actions"
            rows = c.execute(q + (" WHERE incident_id = ?" if incident_id else "") + " ORDER BY id DESC",
                             (incident_id,) if incident_id else ()).fetchall()
        return [dict(zip(["id", "incident_id", "action", "assignee", "note", "created_at"], r)) for r in rows]

    def forecast(self, merchant=None, target="n_tx"):
        fr = self.r.forecast.get(target)
        if not fr:
            return None
        hist = self.series(start=(pd.Timestamp(self.last_date) - pd.Timedelta(days=27)).strftime("%Y-%m-%d"), merchant=merchant)
        key = "transactions" if target == "n_tx" else "value"
        if merchant:
            f = fr["forecast"][fr["forecast"].merchant_id == merchant]
            pts = [dict(date=r.date.strftime("%Y-%m-%d"), p10=_f(r.p10, 1), p50=_f(r.p50, 1), p90=_f(r.p90, 1), alert=r.alert,
                        shap=self._fc_shap(r.shap) if hasattr(r, "shap") else None)
                   for r in f.itertuples()]
            bt = fr["backtest"]
            bt = bt[bt.merchant_id == merchant] if len(bt) else bt
        else:
            pts = [dict(date=r.date.strftime("%Y-%m-%d"), p10=_f(r.p10, 1), p50=_f(r.p50, 1), p90=_f(r.p90, 1), alert=None)
                   for r in fr["network"].itertuples()]
            bt = fr["backtest"].groupby(["origin", "date"]).agg(p50=("p50", "sum"), actual=("actual", "sum"),
                                                                p10=("p10", "sum"), p90=("p90", "sum")).reset_index() if len(fr["backtest"]) else fr["backtest"]
        btl = [dict(origin=r.origin.strftime("%Y-%m-%d"), date=r.date.strftime("%Y-%m-%d"), p50=_f(r.p50, 1),
                    actual=_f(r.actual, 1)) for r in bt.itertuples()] if len(bt) else []
        return dict(target=target, origin=fr["origin"], history=[dict(date=h["date"], actual=h[key]) for h in hist],
                    forecast=pts, backtest=btl, metrics=fr["metrics"], importance=fr["importance"])

    @staticmethod
    def _fc_shap(sh):
        from .pipeline.xai import FC_LABEL
        items = [dict(feature=k, label=FC_LABEL.get(k, k), value=sh["features"].get(k), phi=v,
                      effect_pct=round((np.exp(v) - 1) * 100, 1)) for k, v in sh["values"].items()]
        items.sort(key=lambda x: -abs(x["phi"]))
        return dict(base=sh["base"], level=sh["level"], items=items,
                    formula="LightGBM explainer = expm1( log1p(level) + base + Σ contributions ); "
                            "served forecast = mean of the selected model(s) in artifacts/model_selection.json")

    def forecast_alerts(self):
        fr = self.r.forecast.get("n_tx")
        if not fr:
            return []
        f = fr["forecast"]
        a = f[f.alert.notna()]
        return [dict(merchant_id=r.merchant_id, date=r.date.strftime("%Y-%m-%d"), alert=r.alert, p50=_f(r.p50, 1),
                     level=_f(r.level, 1), category=self.cat_of.get(r.merchant_id)) for r in a.itertuples()]

    def rootcause(self, start=None, end=None):
        start = start or self.dates[0]
        end = end or self.last_date
        t = self._filter_tx(start, end)
        t = t.assign(dec=t.transaction_status.eq("Declined"))
        ch = t.groupby([t.date.dt.strftime("%Y-%m-%d"), "payment_channel"]).dec.mean().unstack()
        cat_n = t.groupby([t.date.dt.strftime("%Y-%m-%d"), "merchant_category"]).size().unstack(fill_value=0)
        cat_norm = cat_n / cat_n.median()
        # channel x hour rejection on the worst day
        worst = ch.max(axis=1).idxmax() if len(ch) else None
        heat = None
        if worst:
            w = t[t.date == pd.Timestamp(worst)]
            hh = w.groupby(["payment_channel", "hour"]).dec.mean().unstack().reindex(columns=range(24))
            heat = dict(date=worst, channels=hh.index.tolist(),
                        values=[[None if pd.isna(v) else round(float(v), 3) for v in row] for row in hh.values])
        # correlation of merchant anomaly scores (co-movement)
        d = self._filter_daily(start, end)
        sim = d[d.is_anomaly == 1].groupby("date_str").merchant_id.nunique()
        return dict(
            systemic=[{k: v for k, v in s.items()} for s in self.r.systemic if start <= s["date"] <= end],
            channel_rejection=dict(dates=ch.index.tolist(), channels=ch.columns.tolist(),
                                   values=[[None if pd.isna(v) else round(float(v), 4) for v in row] for row in ch.values]),
            category_volume=dict(dates=cat_norm.index.tolist(), categories=cat_norm.columns.tolist(),
                                 values=[[round(float(v), 3) for v in row] for row in cat_norm.values]),
            channel_hour_worst_day=heat,
            simultaneous_anomalies=[dict(date=k, merchants=int(v)) for k, v in sim.items()],
            holidays={d: n for d, n in config.HOLIDAYS.items() if start <= d <= end},
        )

    def model_card(self):
        from .pipeline.xai import FC_LABEL
        xg = dict(self.r.models.get("xai_global", {}))
        fi = self.r.forecast.get("n_tx", {}).get("importance", {})
        xg["forecast_importance"] = sorted([dict(feature=k, label=FC_LABEL.get(k, k), mean_abs=v) for k, v in fi.items()],
                                           key=lambda x: -x["mean_abs"])
        return dict(evaluation=self.evaluation, holdout=self.holdout, cleaning=self.r.cleaning, meta=self.r.meta, xai=xg,
                    forecast_metrics={k: v["metrics"] for k, v in self.r.forecast.items()})
