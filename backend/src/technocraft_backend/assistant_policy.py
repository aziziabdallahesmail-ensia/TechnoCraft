"""Local privacy and vocabulary gates, shared by prompts and output validation."""

import re
import unicodedata

from .ml.config import FORBIDDEN_TERMS

CARD = re.compile(
    r"(?<![\w.])(?:\d[ -]?){13,19}(?![\w.])|\d{4}\s*\d{2}\*+\s*\*+\s*\d{4}|"
    r"masked_pan|fingerprint|cardholder|card number|card identifier|numero de carte|"
    r"رقم البطاقة|\b(?:pan|cvv|iban)\b|postgres(?:ql)?://|AIza[\w-]+",
    re.I,
)
RESTRICTED = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(t) for t in FORBIDDEN_TERMS) + r"|احتيال|نصب|تزوير)(?!\w)",
    re.I,
)


def normalize(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    )


def language(text):
    text = normalize(text)
    if re.search(r"[\u0600-\u06ff]|\b(wach|wesh|chhal|ch7al|3lach|kifach|lyoum)\b", text):
        return "dz"
    if re.search(r"\b(combien|quel|quelle|quels|quelles|pourquoi|montre|taux|commercants)\b", text):
        return "fr"
    return "en"


def local_reason(text):
    text = normalize(text)
    if CARD.search(text):
        return "privacy"
    if RESTRICTED.search(text):
        return "restricted"
    if re.search(r"\b(weather|meteo|football|recipe|recette|politics|politique)\b", text):
        return "out_of_scope"
    return None


def safe_output(text):
    normalized = normalize(text)
    return not CARD.search(normalized) and not RESTRICTED.search(normalized)


def refusal(lang, reason="restricted", *, arabic=False):
    if lang == "dz" and arabic:
        messages = {
            "privacy": (
                "معلومات البطاقات والأشخاص ما تتعرضش. "
                "نقدر نوريك النشاط حسب التاجر، قناة الدفع ولا النهار."
            ),
            "out_of_scope": (
                "هذا السؤال خارج المجال تاعي. نقدر نجاوب على نشاط الدفع، "
                "التجار والاضطرابات التشغيلية لي تقاست."
            ),
            "restricted": (
                "نقدر غير نشرح الاضطرابات التشغيلية المقاسة، كيما انقطاع الخدمة، "
                "رفض الدفع ولا تغيّر النشاط. ما نقدرش نتهم التجار."
            ),
            "read_only": (
                "هذا المساعد يقرا برك وما يبدّل حتى بيانات. "
                "نقدر نعاونك تشوف نشاط الدفع والاضطرابات التشغيلية."
            ),
        }
        return messages.get(reason, messages["restricted"])
    messages = {
        "privacy": {
            "en": (
                "Card and personal data are unavailable. I can show payment "
                "activity by merchant, channel or day."
            ),
            "fr": (
                "Les données de carte et les données personnelles sont "
                "indisponibles. Je peux montrer l’activité par commerçant, canal ou"
                " jour."
            ),
            "dz": (
                "Les données ta3 les cartes w les personnes ma yetwerrawch. Najem "
                "nwerilek l’activité par commerçant, canal wela nhar."
            ),
        },
        "out_of_scope": {
            "en": (
                "That is outside my scope. I can answer questions about payment "
                "activity, merchants and measured operational anomalies in this "
                "dashboard."
            ),
            "fr": (
                "Cette question sort de mon périmètre. Je peux répondre sur "
                "l’activité des paiements, les commerçants et les anomalies "
                "opérationnelles mesurées."
            ),
            "dz": (
                "Had so2al barra 3la périmètre ta3i. Najem nejaweb 3la les "
                "paiements, les commerçants w les anomalies opérationnelles."
            ),
        },
        "restricted": {
            "en": (
                "I can only describe measured operational anomalies, such as "
                "interruptions, declines or unusual activity. I cannot make "
                "accusations about merchants."
            ),
            "fr": (
                "Je peux uniquement décrire les anomalies opérationnelles mesurées "
                ": interruptions, rejets ou activité inhabituelle. Je ne peux pas "
                "porter d’accusations sur les commerçants."
            ),
            "dz": (
                "Najem nchouf ghir les anomalies opérationnelles : interruptions, "
                "rejets wela activité machi kima l’habitude. Ma nejjamch nettaham "
                "les commerçants."
            ),
        },
        "read_only": {
            "en": (
                "This assistant is read-only. I can help you inspect payment "
                "activity and operational anomalies."
            ),
            "fr": (
                "Cet assistant est en lecture seule. Je peux vous aider à consulter"
                " l’activité et les anomalies opérationnelles."
            ),
            "dz": (
                "Had l’assistant yqra bark. Najem n3awnek tchouf l’activité w les "
                "anomalies opérationnelles."
            ),
        },
    }
    return messages.get(reason, messages["restricted"])[lang]
