"""E2 — "Ask the Dashboard": read-only, grounded, on-premise conversational analyst.

Architecture choice (data residency / banking secrecy): NO external LLM API.
The assistant is a deterministic semantic parser (intent + entities, FR / EN /
Algerian Darija in Latin or Arabic script) that routes each question to a
read-only tool over the platform's *computed* metrics, and renders the answer
from templates. Every answer carries its evidence (the exact numbers and the
source endpoint) and a deep link to the screen where the operator can check
it. Out-of-scope, card-data and prohibited-wording requests are refused
honestly. (An on-prem LLM can be plugged in later for phrasing only; numbers
would still come from these tools.)
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

from .. import config

MONTHS = {"jan": 1, "janv": 1, "january": 1, "janvier": 1, "feb": 2, "fev": 2, "february": 2, "fevrier": 2,
          "mar": 3, "march": 3, "mars": 3, "apr": 4, "avr": 4, "april": 4, "avril": 4, "may": 5, "mai": 5,
          "jun": 6, "june": 6, "juin": 6, "jul": 7, "july": 7, "juillet": 7, "aug": 8, "august": 8, "aout": 8,
          "sep": 9, "sept": 9, "september": 9, "septembre": 9, "oct": 10, "october": 10, "octobre": 10,
          "nov": 11, "november": 11, "novembre": 11, "dec": 12, "december": 12, "decembre": 12}

CHANNEL_KW = {
    "E-commerce (CIB / Edahabia)": ["e-commerce", "ecommerce", "e commerce", "online", "en ligne", "cib", "edahabia", "web", "internet"],
    "TPE / POS Terminal": ["tpe", "pos", "terminal", "terminaux"],
    "Mobile App": ["mobile", "app", "application"],
    "Contactless / NFC": ["nfc", "contactless", "sans contact"],
    "Bank Transfer / Virement": ["virement", "transfer", "transfert"],
}

DARIJA = ["wach", "wesh", "chhal", "ch7al", "kifach", "kifeh", "rah", "rahi", "lyoum", "lyum", "ghodwa", "bezzaf",
          "chkoun", "3lach", "lach", "kayen", "kayn", "wech", "dyal", "ta3", "lbareh", "elbareh", "sema", "mlih",
          "شحال", "واش", "كيفاش", "علاش", "اليوم", "غدوة", "شكون", "بزاف", "تاع", "راه", "كاين"]
FRENCH = ["quel", "quels", "quelle", "combien", "pourquoi", "commerçant", "commercant", "taux", "rejet", "aujourd",
          "hier", "prévision", "prevision", "semaine", "les", "des", "est-ce", "comment", "montre", "incident", "baisse"]

OUT_OF_SCOPE_HINTS = ["weather", "météo", "meteo", "football", "match", "recipe", "recette", "president", "bitcoin",
                      "stock price", "bourse", "politique", "politics", "joke", "blague"]
CARD_HINTS = ["masked_pan", "pan", "card number", "numéro de carte", "numero de carte", "carte bancaire du client",
              "cardholder", "porteur", "client name", "nom du client", "iban", "cvv", "رقم البطاقة"]


def _norm(s: str) -> str:
    s = s.lower()
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def detect_lang(q: str) -> str:
    ql = _norm(q)
    toks = set(re.findall(r"[\w؀-ۿ']+", ql))
    if any(w in toks or w in q for w in DARIJA):
        return "dz"
    if sum(_norm(w) in toks or _norm(w) in ql for w in FRENCH) >= 1 and not re.search(r"\b(what|which|how|why|show|the)\b", ql):
        return "fr"
    return "en"


class Assistant:
    def __init__(self, store):
        self.s = store

    # ------------------------------------------------------------- entities
    def _dates(self, q: str):
        ql = _norm(q)
        last = pd.Timestamp(self.s.last_date)
        found = [pd.Timestamp(x) for x in re.findall(r"20\d\d-\d\d-\d\d", q)]
        for d, mo in re.findall(r"\b(\d{1,2})[/.](\d{1,2})\b", ql):
            try:
                found.append(pd.Timestamp(year=2026, month=int(mo), day=int(d)))
            except ValueError:
                pass
        for a, b in re.findall(r"\b(\d{1,2})\s*(?:er)?\s+([a-z]{3,9})\b", ql) + [(y, x) for x, y in re.findall(r"\b([a-z]{3,9})\s+(\d{1,2})\b", ql)]:
            if b in MONTHS:
                try:
                    found.append(pd.Timestamp(year=2026, month=MONTHS[b], day=int(a)))
                except ValueError:
                    pass
        if re.search(r"\b(today|aujourd|lyoum|lyum|اليوم|latest|dernier jour)", ql):
            found.append(last)
        if re.search(r"\b(yesterday|hier|lbareh|elbareh|البارح)", ql):
            found.append(last - pd.Timedelta(days=1))
        week = bool(re.search(r"(last week|this week|cette semaine|semaine derniere|hed ssimana|الأسبوع|7 days|7 jours)", ql))
        return sorted(set(found)), week

    def _merchant(self, q):
        m = re.search(r"mer[-\s]?(\d{4})", q, re.I)
        return f"MER-{m.group(1)}" if m else None

    def _channel(self, q):
        ql = _norm(q)
        for ch, kws in CHANNEL_KW.items():
            if any(re.search(r"(?<![a-z])" + re.escape(_norm(k)) + r"(?![a-z])", ql) for k in kws):
                return ch
        return None

    def _category(self, q):
        ql = _norm(q)
        for c in self.s.meta()["categories"]:
            head = _norm(c.split(" ")[0])
            if head in ql:
                return c
        return None

    # ------------------------------------------------------------- answer
    def ask(self, q: str) -> dict:
        q = (q or "").strip()
        lang = detect_lang(q)
        ql = _norm(q)
        T = lambda en, fr, dz=None: {"en": en, "fr": fr, "dz": dz or fr}[lang]
        base = dict(question=q, lang=lang, evidence=[], links=[], table=None, refused=False)

        if not q:
            return {**base, "intent": "empty", "answer": T("Ask me about merchants, anomalies, incidents or forecasts.",
                                                           "Posez une question sur les commerçants, anomalies, incidents ou prévisions.")}
        if any(t in ql for t in config.FORBIDDEN_TERMS):
            return {**base, "intent": "refusal_wording", "refused": True, "answer": T(
                "I can't answer in those terms. This platform monitors operational anomalies only (outages, rejections, "
                "drops, surges) and never qualifies a merchant's behaviour beyond that. I can show you the operational "
                "anomalies and their measured causes instead.",
                "Je ne peux pas répondre en ces termes. Cette plateforme surveille uniquement des anomalies opérationnelles "
                "(pannes, rejets, baisses, pics) et ne qualifie jamais le comportement d'un commerçant au-delà. Je peux vous "
                "montrer les anomalies opérationnelles et leurs causes mesurées.",
                "Ma nejjamch nejaweb b had l'kalimat. La plateforme tchouf ghir les anomalies opérationnelles (pannes, rejets, "
                "baisses, pics). Nwerrilek les anomalies w les causes ta3hom ila t7ebb.")}
        if any(_norm(t) in ql for t in CARD_HINTS):
            return {**base, "intent": "refusal_privacy", "refused": True, "answer": T(
                "Card numbers and cardholder data are never exposed by this platform (banking secrecy). I can give you "
                "aggregated figures per merchant, channel or day instead.",
                "Les numéros de carte et données des porteurs ne sont jamais exposés (secret bancaire). Je peux fournir des "
                "chiffres agrégés par commerçant, canal ou jour.",
                "Les numéros ta3 les cartes ma yetwerrawch (secret bancaire). Najem n3tik des chiffres agrégés par commerçant wela canal.")}
        if any(_norm(t) in ql for t in OUT_OF_SCOPE_HINTS):
            return {**base, "intent": "out_of_scope", "refused": True, "answer": T(
                "That is outside what I can answer: I only use the payment-activity metrics computed by this platform.",
                "Cette question sort de mon périmètre : je n'utilise que les indicateurs d'activité calculés par la plateforme.",
                "Had so2al barra 3la la plateforme: nejaweb ghir 3la les indicateurs ta3 les paiements.")}

        m = self._merchant(q)
        dates, week = self._dates(q)
        ch = self._channel(q)
        cat = self._category(q)

        if re.search(r"(forecast|prevision|prevoir|next week|semaine prochaine|ghodwa|demain|tomorrow|upcoming|a venir|look ahead|غدوة)", ql):
            return {**base, **self._forecast(m, T)}
        if re.search(r"(holiday|ferie|feriee|1er novembre|revolution|عطلة|3otla)", ql):
            return {**base, **self._holiday(T)}
        if re.search(r"(incident|priorit|first|d'abord|urgent|triage|queue|what first|par quoi|wach ndir|اولوية)", ql) and not m:
            return {**base, **self._triage(dates, T)}
        if m and re.search(r"(why|pourquoi|3lach|lach|علاش|explain|explique|cause|happened|s'est passe)", ql) or (m and dates):
            return {**base, **self._explain(m, dates, T)}
        if m:
            return {**base, **self._merchant_status(m, T)}
        if ch and re.search(r"(reject|rejet|declin|refus|echec|fail)", ql):
            return {**base, **self._channel_rejections(ch, dates, T)}
        if re.search(r"(top|highest|most|plus (de|eleve)|worst|pire|classement|rank|bezzaf)", ql) and re.search(r"(reject|rejet|declin)", ql):
            return {**base, **self._rank("rejection_rate", T, cat)}
        if re.search(r"(top|highest|most|largest|biggest|plus gros|classement|rank)", ql) and re.search(r"(value|montant|amount|chiffre|revenue)", ql):
            return {**base, **self._rank("value_total", T, cat)}
        if re.search(r"(health|sante|risk|risque|fragile|watch|surveiller)", ql):
            return {**base, **self._rank("health", T, cat)}
        if re.search(r"(anomal|problem|probleme|mochkil|mouchkil|wrong|alert|alerte|flag|signal|مشكل)", ql):
            return {**base, **self._anomalies(dates, week, cat, T)}
        if re.search(r"(how many|combien|chhal|ch7al|شحال|volume|transactions|kpi|activit|network|reseau|global|overview|resume|summary)", ql) or dates:
            return {**base, **self._kpis(dates, week, ch, cat, T)}
        return {**base, "intent": "unknown", "refused": True, "answer": T(
            "I'm not sure I understood. Try: 'What should I handle first?', 'Why was MER-2729 flagged on 3 Nov?', "
            "'Rejection rate on e-commerce on 5 Nov', 'Forecast for next week', 'Merchants at risk'.",
            "Je n'ai pas compris. Essayez : « Par quoi commencer ? », « Pourquoi MER-2729 le 3 nov ? », "
            "« Taux de rejet e-commerce le 5 nov », « Prévision semaine prochaine », « Commerçants à risque ».",
            "Ma fhemtch mlih. Jarreb: « wach ndir lowel? », « 3lach MER-2729 f 3 nov? », « chhal rejets e-commerce 5 nov », « prévision ghodwa ».")}

    # ------------------------------------------------------------- tools
    def _kpis(self, dates, week, ch, cat, T):
        if dates:
            start, end = dates[0].strftime("%Y-%m-%d"), dates[-1].strftime("%Y-%m-%d")
        elif week:
            end = self.s.last_date
            start = (pd.Timestamp(end) - pd.Timedelta(days=6)).strftime("%Y-%m-%d")
        else:
            end = self.s.last_date
            start = end
        k = self.s.kpis(start, end, channel=ch, category=cat)
        c = k["current"]
        scope = " / ".join(x for x in [ch, cat] if x) or T("whole network", "tout le réseau", "kamel le réseau")
        per = start if start == end else f"{start} → {end}"
        ans = T(f"{scope}, {per}: {c['transactions']:,} transactions, {c['value']:,.0f} DZD accepted, rejection rate "
                f"{c['rejection_rate']:.1%}, {c['anomalies']} anomalous merchant-days ({c['merchants_affected']} merchants).",
                f"{scope}, {per} : {c['transactions']:,} transactions, {c['value']:,.0f} DZD acceptés, taux de rejet "
                f"{c['rejection_rate']:.1%}, {c['anomalies']} journées-commerçant anormales ({c['merchants_affected']} commerçants).",
                f"{scope}, {per}: {c['transactions']:,} transactions, {c['value']:,.0f} DZD acceptés, rejets "
                f"{c['rejection_rate']:.1%}, {c['anomalies']} anomalies ({c['merchants_affected']} commerçants).")
        if (hol := config.HOLIDAYS.get(start)) and start == end:
            ans += T(f" Note: {start} is a public holiday ({hol}) — lower shop activity is expected.",
                     f" Note : {start} est férié ({hol}) — une activité réduite des commerces est attendue.")
        ev = [dict(label="transactions", value=c["transactions"]), dict(label="accepted value (DZD)", value=round(c["value"])),
              dict(label="rejection rate", value=round(c["rejection_rate"], 4)), dict(label="anomalous merchant-days", value=c["anomalies"])]
        return dict(intent="kpis", answer=ans, evidence=[dict(e, source=f"/api/kpis?start={start}&end={end}") for e in ev],
                    links=[dict(label=T("Open overview", "Ouvrir la vue d'ensemble"), route=f"/?start={start}&end={end}")])

    def _anomalies(self, dates, week, cat, T):
        if dates:
            start, end = dates[0].strftime("%Y-%m-%d"), dates[-1].strftime("%Y-%m-%d")
        else:
            end = self.s.last_date
            start = (pd.Timestamp(end) - pd.Timedelta(days=6 if week or not dates else 0)).strftime("%Y-%m-%d")
        a = self.s.anomalies(start, end, category=cat)
        if not a:
            return dict(intent="anomalies", answer=T(f"No anomaly detected between {start} and {end}.",
                                                     f"Aucune anomalie détectée entre {start} et {end}.",
                                                     f"Makan hatta anomalie bin {start} w {end}."),
                        evidence=[dict(label="anomalies", value=0, source=f"/api/anomalies?start={start}&end={end}")])
        top = a[:8]
        by = pd.Series([x["signal_label"] for x in a]).value_counts()
        ans = T(f"{len(a)} anomalous merchant-days between {start} and {end} ({len({x['merchant_id'] for x in a})} merchants). "
                f"Most frequent: " + ", ".join(f"{k} ({v})" for k, v in by.items()) + ".",
                f"{len(a)} journées-commerçant anormales entre {start} et {end} ({len({x['merchant_id'] for x in a})} commerçants). "
                f"Les plus fréquentes : " + ", ".join(f"{k} ({v})" for k, v in by.items()) + ".")
        return dict(intent="anomalies", answer=ans,
                    table=dict(columns=["merchant_id", "date", "signal_label", "score", "criticality"],
                               rows=[[x["merchant_id"], x["date"], x["signal_label"], x["score"], x["criticality"]] for x in top]),
                    evidence=[dict(label="anomalies", value=len(a), source=f"/api/anomalies?start={start}&end={end}")],
                    links=[dict(label=T("Open anomalies", "Ouvrir les anomalies"), route=f"/anomalies?start={start}&end={end}")])

    def _triage(self, dates, T):
        as_of = dates[-1].strftime("%Y-%m-%d") if dates else self.s.last_date
        inc = self.s.incidents(as_of)
        open_ = [i for i in inc if i["status"] != "Resolved"] or inc
        if not open_:
            return dict(intent="triage", answer=T("No incident in the queue.", "Aucun incident dans la file."))
        i = open_[0]
        ans = T(f"As of {as_of}, start with #{i['rank']} {i['incident_id']} — {i['title']} ({i['status']}, priority "
                f"{i['priority_score']:.0f}/100, est. impact {i['impact_dzd']:,.0f} DZD). Owner: {i['owner']}. First step: {i['first_steps'][0]}",
                f"Au {as_of}, commencez par #{i['rank']} {i['incident_id']} — {i['title']} ({i['status']}, priorité "
                f"{i['priority_score']:.0f}/100, impact estimé {i['impact_dzd']:,.0f} DZD). Responsable : {i['owner']}. Première action : {i['first_steps'][0]}",
                f"F {as_of}, ebda b #{i['rank']} {i['incident_id']} — {i['title']} ({i['status']}, priorité {i['priority_score']:.0f}/100). "
                f"Mas'oul: {i['owner']}. Awel 7aja: {i['first_steps'][0]}")
        return dict(intent="triage", answer=ans,
                    table=dict(columns=["rank", "incident", "status", "priority", "impact_dzd", "owner"],
                               rows=[[x["rank"], x["title"], x["status"], x["priority_score"], round(x["impact_dzd"]), x["owner"]] for x in inc[:6]]),
                    evidence=[dict(label=k, value=v, source=f"/api/incidents?as_of={as_of}") for k, v in i["priority_components"].items()],
                    links=[dict(label=T("Open triage queue", "Ouvrir la file de triage"), route=f"/triage?as_of={as_of}")])

    def _explain(self, m, dates, T):
        if m not in self.s.merchants:
            return dict(intent="explain", refused=True, answer=T(f"{m} is not a known merchant.", f"{m} n'est pas un commerçant connu."))
        if dates:
            d = dates[0].strftime("%Y-%m-%d")
        else:
            a = self.s.anomalies(merchant=m)
            if not a:
                return self._merchant_status(m, T)
            d = sorted(a, key=lambda x: x["date"])[-1]["date"]
        ex = self.s.explanation(m, d)
        if ex is None:
            return dict(intent="explain", refused=True, answer=T(f"No activity record for {m} on {d}.", f"Aucune donnée pour {m} le {d}."))
        f = ex["facts"]
        txt = f["text_fr"] if T("en", "fr") == "fr" else f["text_en"]
        flag = f.get("flagged")
        if not flag:
            ans = T(f"{m} was NOT flagged on {d} (score {f['anomaly_score']:.0f}/100, below the {config.THRESHOLD_OPEN:.0f} threshold). ",
                    f"{m} n'a PAS été signalé le {d} (score {f['anomaly_score']:.0f}/100, sous le seuil de {config.THRESHOLD_OPEN:.0f}). ") + ex["xai"]["why"]
            hc = ex["xai"].get("holiday_counterfactual")
            if hc:
                ans += " " + hc["text"]
        else:
            ans = txt["headline"] + " " + ex["xai"]["why"] + " " + " ".join(txt["details"][:2]) + (" " + txt["impact"] if txt["impact"] else "") + " → " + txt["action"]
        ev = [dict(label=k, value=v["recomputed"], source="raw transactions (verified)") for k, v in ex["verification"]["checks"].items()]
        return dict(intent="explain", answer=ans, evidence=ev,
                    links=[dict(label=T("Open explanation", "Ouvrir l'explication"), route=f"/anomaly/{m}/{d}")])

    def _merchant_status(self, m, T):
        if m not in self.s.merchants:
            return dict(intent="merchant", refused=True, answer=T(f"{m} is not a known merchant.", f"{m} n'est pas un commerçant connu."))
        ml = {x["merchant_id"]: x for x in self.s.merchant_list()}[m]
        a = self.s.anomalies(merchant=m)
        last = a[0] if a else None
        ans = T(f"{m} ({ml['category']}): health {ml['health']:.0f}/100, status {ml['status']}, {ml['avg_daily_tx']} transactions/day on average, "
                f"rejection rate {ml['rejection_rate']:.1%}. {len(a)} anomalous days in total"
                + (f"; strongest: {last['signal_label']} on {last['date']} (score {last['score']:.0f})." if last else "."),
                f"{m} ({ml['category']}) : santé {ml['health']:.0f}/100, statut {ml['status']}, {ml['avg_daily_tx']} transactions/jour en moyenne, "
                f"taux de rejet {ml['rejection_rate']:.1%}. {len(a)} journées anormales au total"
                + (f" ; la plus forte : {last['signal_label']} le {last['date']} (score {last['score']:.0f})." if last else "."))
        return dict(intent="merchant", answer=ans,
                    evidence=[dict(label="health", value=ml["health"], source=f"/api/merchants/{m}"),
                              dict(label="anomalous days", value=len(a), source=f"/api/anomalies?merchant={m}")],
                    links=[dict(label=T("Open merchant", "Ouvrir le commerçant"), route=f"/merchants/{m}")])

    def _channel_rejections(self, ch, dates, T):
        sys = [s for s in self.s.r.systemic if s.get("channel") == ch and s["kind"] == "CHANNEL_REJECTIONS"]
        if dates:
            d = dates[0].strftime("%Y-%m-%d")
            k = self.s.kpis(d, d, channel=ch)["current"]
            hit = [s for s in sys if s["date"] == d]
            ans = T(f"{ch} on {d}: rejection rate {k['rejection_rate']:.1%} over {k['transactions']} payments.",
                    f"{ch} le {d} : taux de rejet {k['rejection_rate']:.1%} sur {k['transactions']} paiements.")
            if hit:
                s = hit[0]
                ans += T(f" Network incident {s['incident_id']}: {s['rate_in_window']:.0%} rejected between {s['hour_start']:02d}:00 and "
                         f"{s['hour_end']:02d}:59 (vs {s['baseline_rate']:.1%} usually), {s['merchants_impacted']} merchants impacted.",
                         f" Incident réseau {s['incident_id']} : {s['rate_in_window']:.0%} de rejets entre {s['hour_start']:02d}:00 et "
                         f"{s['hour_end']:02d}:59 (contre {s['baseline_rate']:.1%} habituellement), {s['merchants_impacted']} commerçants touchés.")
            return dict(intent="channel", answer=ans, evidence=[dict(label="rejection rate", value=round(k["rejection_rate"], 4),
                                                                      source=f"/api/kpis?start={d}&end={d}&channel={ch}")],
                        links=[dict(label=T("Open root-cause view", "Ouvrir l'analyse des causes"), route="/network")])
        b = {x["key"]: x for x in self.s.breakdown("channel")}.get(ch)
        ans = T(f"{ch}: overall rejection rate {b['rejection_rate']:.1%}. Network incidents on this channel: {len(sys)}"
                + (" (" + ", ".join(s["date"] for s in sys) + ")." if sys else "."),
                f"{ch} : taux de rejet global {b['rejection_rate']:.1%}. Incidents réseau sur ce canal : {len(sys)}"
                + (" (" + ", ".join(s["date"] for s in sys) + ")." if sys else "."))
        return dict(intent="channel", answer=ans, evidence=[dict(label="rejection rate", value=b["rejection_rate"], source="/api/breakdown/channel")],
                    links=[dict(label=T("Open root-cause view", "Ouvrir l'analyse des causes"), route="/network")])

    def _rank(self, key, T, cat):
        ml = self.s.merchant_list()
        if cat:
            ml = [x for x in ml if x["category"] == cat]
        rev = key != "health"
        top = sorted(ml, key=lambda x: x[key] or 0, reverse=rev)[:5]
        lab = {"rejection_rate": T("rejection rate", "taux de rejet"), "value_total": T("accepted value", "montant accepté"),
               "health": T("health score (lowest first)", "score de santé (plus faibles d'abord)")}[key]
        fmt = (lambda v: f"{v:.1%}") if key == "rejection_rate" else (lambda v: f"{v:,.0f}")
        ans = T(f"Top merchants by {lab}: ", f"Classement par {lab} : ") + ", ".join(f"{x['merchant_id']} ({fmt(x[key])})" for x in top) + "."
        return dict(intent="rank", answer=ans, table=dict(columns=["merchant_id", "category", key],
                                                           rows=[[x["merchant_id"], x["category"], x[key]] for x in top]),
                    evidence=[dict(label=x["merchant_id"], value=x[key], source="/api/merchants") for x in top],
                    links=[dict(label=T("Open merchants", "Ouvrir les commerçants"), route="/merchants")])

    def _forecast(self, m, T):
        f = self.s.forecast(m)
        if not f:
            return dict(intent="forecast", refused=True, answer=T("Forecast not available.", "Prévision indisponible."))
        pts = f["forecast"]
        tot = sum(p["p50"] for p in pts)
        lo, hi = sum(p["p10"] for p in pts), sum(p["p90"] for p in pts)
        who = m or T("the network", "le réseau", "le réseau")
        alerts = [a for a in self.s.forecast_alerts() if (not m or a["merchant_id"] == m)]
        mt = f["metrics"]
        ans = T(f"Forecast for {who}, {pts[0]['date']} → {pts[-1]['date']}: about {tot:,.0f} transactions (80% range {lo:,.0f}–{hi:,.0f}). "
                f"Backtest error {mt.get('wape_model', 0):.0%} vs {mt.get('wape_seasonal_naive', 0):.0%} for a same-weekday-last-week rule.",
                f"Prévision pour {who}, {pts[0]['date']} → {pts[-1]['date']} : environ {tot:,.0f} transactions (intervalle 80 % {lo:,.0f}–{hi:,.0f}). "
                f"Erreur en backtest {mt.get('wape_model', 0):.0%} contre {mt.get('wape_seasonal_naive', 0):.0%} pour la règle « même jour semaine dernière ».")
        if alerts:
            ans += T(f" {len(alerts)} look-ahead alert(s): ", f" {len(alerts)} alerte(s) anticipée(s) : ") + ", ".join(
                f"{a['merchant_id']} {a['date']} {a['alert']}" for a in alerts[:4]) + "."
        return dict(intent="forecast", answer=ans,
                    table=dict(columns=["date", "p10", "p50", "p90"], rows=[[p["date"], p["p10"], p["p50"], p["p90"]] for p in pts]),
                    evidence=[dict(label="backtest WAPE", value=mt.get("wape_model"), source="/api/forecast"),
                              dict(label="80% coverage (calibrated)", value=mt.get("coverage80_calibrated"), source="/api/forecast")],
                    links=[dict(label=T("Open forecast", "Ouvrir les prévisions"), route=f"/forecast{'?merchant=' + m if m else ''}")])

    def _holiday(self, T):
        hol = {d: n for d, n in config.HOLIDAYS.items() if self.s.dates[0] <= d <= self.s.last_date}
        if not hol:
            return dict(intent="holiday", answer=T("No public holiday in the data period.", "Aucun jour férié sur la période."))
        d, n = next(iter(hol.items()))
        day = self.s.daily[self.s.daily.date_str == d]
        by = day.groupby("merchant_category").apply(lambda g: g.n_tx.sum() / max(g.exp_n_tx.sum() / g.holiday_factor.mean(), 1), include_groups=False)
        flagged = int(day.is_anomaly.sum())
        ans = T(f"{d} is {n}. Activity fell to " + ", ".join(f"{k} {v:.0%}" for k, v in by.sort_values().items()) +
                f" of normal. The engine measures this holiday effect on peer merchants and adjusts expectations, so {flagged} merchants were flagged that day.",
                f"Le {d} est « {n} ». L'activité est tombée à " + ", ".join(f"{k} {v:.0%}" for k, v in by.sort_values().items()) +
                f" du niveau normal. Le moteur mesure cet effet férié sur les commerçants similaires et ajuste les attentes : {flagged} commerçant(s) signalé(s) ce jour-là.")
        return dict(intent="holiday", answer=ans, evidence=[dict(label=k, value=round(float(v), 3), source="/api/heatmap") for k, v in by.items()],
                    links=[dict(label=T("Open overview", "Ouvrir la vue d'ensemble"), route="/")])
