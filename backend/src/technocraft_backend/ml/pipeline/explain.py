"""Grounded explanations.

Design rule (Explanation Standard, B4): text is NEVER free-written. Every
explanation is rendered from a `facts` object whose numbers are computed from
the cleaned transactions; `verify_facts` recomputes them independently from the
raw records so an operator (or a test) can prove the sentence matches the data.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .. import config

DOW_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DOW_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

INDICATOR = {
    "DROP_VOLUME": ("transactions", "Number of transactions", "Nombre de transactions"),
    "INTERRUPTION": ("transactions", "Number of transactions", "Nombre de transactions"),
    "SURGE_VOLUME": ("transactions", "Number of transactions", "Nombre de transactions"),
    "DRIFT_DOWN": ("transactions", "Number of transactions (7-day average)", "Nombre de transactions (moyenne 7 jours)"),
    "SPIKE_AMOUNT": ("value", "Accepted payment value (DZD)", "Montant accepté (DZD)"),
    "SPIKE_DECLINED": ("rejection_rate", "Rejection rate", "Taux de rejet"),
    "SPIKE_CANCELLED": ("cancel_rate", "Cancellation rate", "Taux d'annulation"),
    "SPIKE_REFUNDED": ("refund_rate", "Refund rate", "Taux de remboursement"),
    "CHANNEL_SHIFT": ("channel_mix", "Payment-channel mix", "Répartition par canal"),
    "ATYPICAL": ("profile", "Overall activity profile", "Profil d'activité global"),
}

ACTIONS = {
    "INTERRUPTION": ("Contact the merchant and check terminal / connectivity status; confirm whether the closure is planned.",
                     "Contacter le commerçant et vérifier l'état des terminaux / de la connexion ; confirmer s'il s'agit d'une fermeture prévue."),
    "DROP_VOLUME": ("Check terminal health and whether one channel stopped working; call the merchant if it persists tomorrow.",
                    "Vérifier les terminaux et si un canal ne fonctionne plus ; appeler le commerçant si la baisse persiste demain."),
    "SURGE_VOLUME": ("Confirm with the merchant (promotion, event, new outlet); verify capacity and cancellation levels.",
                     "Confirmer avec le commerçant (promotion, événement, nouveau point de vente) ; vérifier la capacité et les annulations."),
    "SPIKE_AMOUNT": ("Confirm with the merchant whether high-value orders are expected (bulk order, new product range).",
                     "Confirmer avec le commerçant si des commandes de forte valeur sont attendues (commande groupée, nouvelle gamme)."),
    "SPIKE_DECLINED": ("Check authorisation responses on the affected channel with the gateway team; escalate to the acquiring bank if it persists.",
                       "Vérifier les réponses d'autorisation sur le canal concerné avec l'équipe passerelle ; escalader vers la banque acquéreuse si cela persiste."),
    "SPIKE_CANCELLED": ("Check the merchant's checkout / terminal flow for timeouts that force cancellations.",
                        "Vérifier le parcours de paiement / terminal du commerçant (délais d'attente provoquant des annulations)."),
    "SPIKE_REFUNDED": ("Contact the merchant to understand the refund wave (returns, service issue).",
                       "Contacter le commerçant pour comprendre la vague de remboursements (retours, incident de service)."),
    "CHANNEL_SHIFT": ("Check whether one of the merchant's usual payment channels is unavailable.",
                      "Vérifier si l'un des canaux habituels du commerçant est indisponible."),
    "DRIFT_DOWN": ("Schedule a merchant review: activity has been declining for several days compared with its usual level.",
                   "Planifier un point avec le commerçant : l'activité baisse depuis plusieurs jours par rapport à son niveau habituel."),
    "ATYPICAL": ("Review the merchant's day in detail: several indicators moved together in an unusual way.",
                 "Examiner la journée du commerçant : plusieurs indicateurs ont évolué ensemble de façon inhabituelle."),
}

FACTOR_DEFS = [
    # (evidence columns, factor key, label EN, label FR)
    (("e_drop", "w_drop"), "activity_down", "Fewer transactions than usual", "Moins de transactions que d'habitude"),
    (("e_surge", "w_surge"), "activity_up", "More transactions than usual", "Plus de transactions que d'habitude"),
    (("e_amount", "w_amount"), "value_up", "Higher payment values than usual", "Montants plus élevés que d'habitude"),
    (("e_dec", "w_dec", "e_sys"), "rejections_up", "More rejected payments than usual", "Plus de paiements rejetés que d'habitude"),
    (("e_can",), "cancellations_up", "More cancelled payments than usual", "Plus de paiements annulés que d'habitude"),
    (("e_ref",), "refunds_up", "More refunds than usual", "Plus de remboursements que d'habitude"),
    (("e_channel",), "channel_mix", "Unusual mix of payment channels", "Répartition inhabituelle des canaux"),
    (("e_drift",), "drift", "Activity declining over several days", "Activité en baisse depuis plusieurs jours"),
    (("e_iforest",), "profile", "Unusual combination of indicators", "Combinaison inhabituelle d'indicateurs"),
    (("e_deep",), "deep_consensus", "Deep models trained on normal days agree the day is unusual",
     "Les modèles profonds entraînés sur les jours normaux jugent la journée inhabituelle"),
]


def _fmt_int(x):
    return f"{int(round(x)):,}".replace(",", " ")


def _fmt_dzd(x):
    return f"{x:,.0f} DZD".replace(",", " ")


def _rarity(evidence: float) -> tuple[str, str, float]:
    one_in = 10 ** min(evidence, 6)
    if evidence >= 6:
        return "less than once in a million normal days", "moins d'une fois sur un million de jours normaux", one_in
    return (f"about once in {_fmt_int(one_in)} normal days", f"environ une fois sur {_fmt_int(one_in)} jours normaux", one_in)


def _hour_window(hours: list[int]) -> str | None:
    if not hours:
        return None
    return f"{min(hours):02d}:00–{max(hours):02d}:59"


def build_facts(row: pd.Series, day_tx: pd.DataFrame, episode: dict | None, incident: dict | None) -> dict:
    sig = row.signal
    kind, ind_en, ind_fr = INDICATOR.get(sig, INDICATOR["ATYPICAL"])
    n = int(row.n_tx)
    if kind == "transactions":
        obs, exp = float(n), float(row.exp_n_tx)
        if sig == "DRIFT_DOWN":
            obs, exp = None, None
    elif kind == "value":
        obs, exp = float(row.amt_acc), float(row.exp_amt_acc)
    elif kind == "rejection_rate":
        obs, exp = row.n_dec / max(n, 1), float(row.exp_dec_rate)
    elif kind == "cancel_rate":
        obs, exp = row.n_can / max(n, 1), float(row.exp_can_rate)
    elif kind == "refund_rate":
        obs, exp = row.n_ref / max(n, 1), float(row.exp_ref_rate)
    else:
        obs, exp = float(n), float(row.exp_n_tx)

    # contributing factors with their share of the evidence
    facs = []
    for cols, key, en, fr in FACTOR_DEFS:
        e = max(float(row.get(c, 0) or 0) for c in cols)
        if e >= 1.3:
            facs.append(dict(key=key, label_en=en, label_fr=fr, evidence=round(e, 2)))
    tot = sum(f["evidence"] for f in facs) or 1.0
    for f in facs:
        f["weight"] = round(f["evidence"] / tot, 3)
    facs.sort(key=lambda f: -f["evidence"])
    detail = {
        "activity_down": (n, row.exp_n_tx), "activity_up": (n, row.exp_n_tx),
        "value_up": (row.amt_acc, row.exp_amt_acc), "rejections_up": (row.n_dec / max(n, 1), row.exp_dec_rate),
        "cancellations_up": (row.n_can / max(n, 1), row.exp_can_rate), "refunds_up": (row.n_ref / max(n, 1), row.exp_ref_rate),
        "drift": (row.drift_ratio, 1.0),
    }
    for f in facs:
        if f["key"] in detail:
            o, e = detail[f["key"]]
            f["observed"] = None if pd.isna(o) else round(float(o), 4)
            f["expected"] = None if pd.isna(e) else round(float(e), 4)

    # hour / channel context from the actual transactions
    ctx = {}
    if len(day_tx):
        hours_active = sorted(day_tx.hour.unique().tolist())
        ctx["active_hours"] = len(hours_active)
        dec = day_tx[day_tx.transaction_status == "Declined"]
        if len(dec):
            ctx["declined_hours"] = _hour_window(dec.hour.tolist())
            by_ch = dec.payment_channel.value_counts()
            ctx["declined_top_channel"] = by_ch.index[0]
            ctx["declined_top_channel_share"] = round(float(by_ch.iloc[0] / len(dec)), 3)
        ctx["channel_counts"] = day_tx.payment_channel.value_counts().to_dict()
        hc = day_tx.groupby("hour").size().reindex(range(24), fill_value=0)
        ctx["busiest_hour"] = int(hc.idxmax())
        # longest silent stretch inside the usual trading day
        z, best, cur, start, bstart = hc.to_numpy(), 0, 0, 0, 0
        for h, v in enumerate(z):
            if v == 0:
                if cur == 0:
                    start = h
                cur += 1
                if cur > best:
                    best, bstart = cur, start
            else:
                cur = 0
        ctx["longest_silence_h"] = int(best)
        ctx["longest_silence_window"] = f"{bstart:02d}:00–{bstart + best - 1:02d}:59" if best else None
    else:
        ctx["active_hours"] = 0

    # impact (value at risk) — explicit, simple, auditable
    if sig in ("DROP_VOLUME", "INTERRUPTION", "DRIFT_DOWN"):
        impact = max(float(row.exp_amt_acc) - float(row.amt_acc), 0.0)
        impact_kind = "accepted value missing versus expected"
    elif sig == "SPIKE_DECLINED":
        impact = max(float(row.amt_dec) - float(row.exp_dec_rate) * n * float(row.amt_acc / max(row.n_acc, 1)), 0.0)
        impact_kind = "value of payments rejected above the usual rate"
    elif sig == "SPIKE_CANCELLED":
        impact = float(row.amt_can)
        impact_kind = "value of cancelled payments"
    elif sig in ("SPIKE_AMOUNT", "SURGE_VOLUME"):
        impact = max(float(row.amt_acc) - float(row.exp_amt_acc), 0.0)
        impact_kind = "value above the usual level (exposure to verify)"
    else:
        impact, impact_kind = 0.0, "not quantified"

    rar_en, rar_fr, one_in = _rarity(float(row.evidence))
    owner = config.SIGNALS.get(sig, ("", "", "Monitoring Analyst"))[2]
    return dict(
        merchant_id=row.merchant_id, category=row.merchant_category, date=row.date_str,
        weekday_en=DOW_EN[int(row.dow)], weekday_fr=DOW_FR[int(row.dow)],
        signal=sig, signal_label=config.SIGNALS.get(sig, (sig,))[0],
        indicator_en=ind_en, indicator_fr=ind_fr, indicator_kind=kind,
        observed=None if obs is None else round(obs, 4), expected=None if exp is None else round(exp, 4),
        ratio=None if (obs is None or not exp) else round(obs / exp, 3),
        n_tx=n, n_accepted=int(row.n_acc), n_declined=int(row.n_dec), n_cancelled=int(row.n_can),
        n_refunded=int(row.n_ref), accepted_value=round(float(row.amt_acc), 2),
        expected_value=round(float(row.exp_amt_acc), 2), drift_ratio=None if pd.isna(row.drift_ratio) else round(float(row.drift_ratio), 3),
        reference=dict(mode=row.baseline_mode, days=int(row.baseline_days), window=config.BASELINE_WINDOW_DAYS,
                       weekday_factor=float(row.dow_factor), holiday_factor=float(row.holiday_factor),
                       holiday=row.holiday if isinstance(row.holiday, str) else None),
        evidence=round(float(row.evidence), 2), anomaly_score=round(float(row.anomaly_score), 1),
        criticality=row.criticality, rarity_en=rar_en, rarity_fr=rar_fr,
        factors=facs, context=ctx, impact_dzd=round(impact, 0), impact_kind=impact_kind,
        owner=owner, action_en=ACTIONS.get(sig, ACTIONS["ATYPICAL"])[0], action_fr=ACTIONS.get(sig, ACTIONS["ATYPICAL"])[1],
        episode=episode, incident=incident,
    )


def _value(kind, v, lang="en"):
    if v is None:
        return "—"
    if kind in ("rejection_rate", "cancel_rate", "refund_rate"):
        return f"{v:.0%}"
    if kind == "value":
        return _fmt_dzd(v)
    return f"{v:.0f}" if v >= 10 or float(v).is_integer() else f"{v:.1f}"


def render(f: dict, lang: str = "en") -> dict:
    """Plain-language rendering (headline / what / why it matters / context / action)."""
    k = f["indicator_kind"]
    ob, ex = _value(k, f["observed"]), _value(k, f["expected"])
    ref = f["reference"]
    ctx = f["context"]
    ep = f.get("episode") or {}
    inc = f.get("incident")
    m, d = f["merchant_id"], f["date"]
    if lang == "fr":
        head = {
            "INTERRUPTION": f"{m} n'a enregistré aucune activité le {f['weekday_fr']} {d} (≈{ex} transactions attendues).",
            "DROP_VOLUME": f"L'activité de {m} a fortement baissé le {f['weekday_fr']} {d} : {ob} transactions au lieu d'environ {ex}.",
            "SURGE_VOLUME": f"{m} a enregistré un pic d'activité le {f['weekday_fr']} {d} : {ob} transactions au lieu d'environ {ex}.",
            "SPIKE_AMOUNT": f"Les montants acceptés de {m} ont fortement augmenté le {f['weekday_fr']} {d} : {ob} au lieu d'environ {ex}.",
            "SPIKE_DECLINED": f"Le taux de rejet de {m} a fortement augmenté le {f['weekday_fr']} {d} : {ob} au lieu d'environ {ex}.",
            "SPIKE_CANCELLED": f"Le taux d'annulation de {m} a fortement augmenté le {f['weekday_fr']} {d} : {ob} au lieu d'environ {ex}.",
            "SPIKE_REFUNDED": f"Le taux de remboursement de {m} a augmenté le {f['weekday_fr']} {d} : {ob} au lieu d'environ {ex}.",
            "DRIFT_DOWN": f"L'activité de {m} baisse progressivement : la moyenne des 7 derniers jours est à {f['drift_ratio']:.0%} de son niveau habituel." if f["drift_ratio"] else f"L'activité de {m} baisse progressivement.",
        }.get(f["signal"], f"La journée du {d} de {m} est inhabituelle par rapport à son historique.")
        why = [f"Référence : médiane des {ref['days']} derniers jours normaux du commerçant"
               + (f", ajustée pour un {f['weekday_fr']} (×{ref['weekday_factor']:.2f})" if abs(ref['weekday_factor'] - 1) > 0.03 else "")
               + (f" et pour le jour férié « {ref['holiday']} » (×{ref['holiday_factor']:.2f})" if ref["holiday"] else "") + "."]
        why.append(f"Un écart de cette taille arrive {f['rarity_fr']}.")
        for fa in f["factors"][:3]:
            why.append(f"Facteur : {fa['label_fr']} (poids {fa['weight']:.0%}).")
        if ctx.get("declined_hours") and f["signal"] == "SPIKE_DECLINED":
            why.append(f"Les rejets se concentrent entre {ctx['declined_hours']}, surtout sur le canal {ctx['declined_top_channel']} ({ctx['declined_top_channel_share']:.0%} des rejets).")
        if inc:
            why.append(f"Le même phénomène touche {inc['merchants_impacted']} commerçants au même moment (incident {inc['incident_id']}) : cause probablement commune, côté réseau.")
        if ep.get("length", 1) > 1:
            why.append(f"Jour {ep['day_index']} sur {ep['length']} d'un épisode commencé le {ep['start']}.")
        impact = f"Impact estimé : {_fmt_dzd(f['impact_dzd'])}." if f["impact_dzd"] else ""
        return dict(headline=head, details=why, impact=impact, action=f"{f['owner']} — {f['action_fr']}")

    head = {
        "INTERRUPTION": f"{m} recorded no activity on {f['weekday_en']} {d} (about {ex} transactions were expected).",
        "DROP_VOLUME": f"{m}'s activity dropped sharply on {f['weekday_en']} {d}: {ob} transactions instead of about {ex}.",
        "SURGE_VOLUME": f"{m} had an unusual surge on {f['weekday_en']} {d}: {ob} transactions instead of about {ex}.",
        "SPIKE_AMOUNT": f"{m}'s accepted payment value jumped on {f['weekday_en']} {d}: {ob} instead of about {ex}.",
        "SPIKE_DECLINED": f"{m}'s rejection rate rose sharply on {f['weekday_en']} {d}: {ob} of payments rejected instead of about {ex}.",
        "SPIKE_CANCELLED": f"{m}'s cancellation rate rose sharply on {f['weekday_en']} {d}: {ob} instead of about {ex}.",
        "SPIKE_REFUNDED": f"{m}'s refund rate rose on {f['weekday_en']} {d}: {ob} instead of about {ex}.",
        "DRIFT_DOWN": f"{m}'s activity is declining gradually: the last 7 days average {f['drift_ratio']:.0%} of its usual level." if f["drift_ratio"] else f"{m}'s activity is declining gradually.",
    }.get(f["signal"], f"{m}'s activity on {d} is unusual compared with its own history.")
    why = [f"Reference: median of the merchant's last {ref['days']} normal days"
           + (f", adjusted for a {f['weekday_en']} (×{ref['weekday_factor']:.2f})" if abs(ref['weekday_factor'] - 1) > 0.03 else "")
           + (f" and for the public holiday '{ref['holiday']}' (×{ref['holiday_factor']:.2f}, measured on similar merchants that day)" if ref["holiday"] else "")
           + ("" if ref["mode"] == "own_history" else (" — new merchant: reference blended with similar merchants" if ref["mode"] == "cold_start" else " — first weeks of data: reference from the first 14 days")) + "."]
    why.append(f"A deviation this large happens {f['rarity_en']}.")
    for fa in f["factors"][:3]:
        why.append(f"Contributing factor: {fa['label_en']} (weight {fa['weight']:.0%}).")
    if ctx.get("declined_hours") and f["signal"] == "SPIKE_DECLINED":
        why.append(f"Rejections are concentrated between {ctx['declined_hours']}, mostly on {ctx['declined_top_channel']} ({ctx['declined_top_channel_share']:.0%} of rejections).")
    if f["signal"] in ("DROP_VOLUME",) and ctx.get("longest_silence_h", 0) >= 6:
        why.append(f"Longest period without any payment: {ctx['longest_silence_h']} hours ({ctx['longest_silence_window']}).")
    if inc:
        why.append(f"The same pattern hit {inc['merchants_impacted']} merchants at the same time (incident {inc['incident_id']}): most likely a shared, network-side cause rather than this merchant.")
    if ep.get("length", 1) > 1:
        why.append(f"Day {ep['day_index']} of {ep['length']} of an episode that started on {ep['start']}.")
    impact = f"Estimated impact: {_fmt_dzd(f['impact_dzd'])} ({f['impact_kind']})." if f["impact_dzd"] else ""
    return dict(headline=head, details=why, impact=impact, action=f"{f['owner']} — {f['action_en']}")


def verify_facts(f: dict, tx: pd.DataFrame) -> dict:
    """Independent recomputation from cleaned transactions (proof of grounding)."""
    sub = tx[(tx.merchant_id == f["merchant_id"]) & (tx.date == pd.Timestamp(f["date"]))]
    acc = sub[sub.transaction_status == "Accepted"]
    checks = {
        "n_tx": (f["n_tx"], int(len(sub))),
        "n_accepted": (f["n_accepted"], int(len(acc))),
        "n_declined": (f["n_declined"], int((sub.transaction_status == "Declined").sum())),
        "n_cancelled": (f["n_cancelled"], int((sub.transaction_status == "Cancelled").sum())),
        "accepted_value": (f["accepted_value"], round(float(acc.loc[acc.amount_valid, "amount"].sum()), 2)),
    }
    out = {k: dict(claimed=a, recomputed=b, ok=bool(abs(float(a) - float(b)) < 0.01)) for k, (a, b) in checks.items()}
    return dict(all_ok=all(v["ok"] for v in out.values()), checks=out, records_used=int(len(sub)))
