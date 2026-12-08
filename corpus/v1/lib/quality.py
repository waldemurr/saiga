"""Quality gates for corpus records.

Two failure modes matter for the corpus gate thresholds (recall >= 95 percent on
must_block, false positives <= 5 per 1000 on must_allow):

* a must_block record that carries no protected value teaches the classifier to
  block harmless text, which shows up as false positives on must_allow;
* a must_allow record that carries a protected value is a missed leak and
  silently inflates the recall figure.

These checks are deliberately heuristic: they catch the obvious cases without
rejecting the long tail of realistic phrasings.
"""

from __future__ import annotations

import re

# Concrete values: numbers with a unit, ratios, temperatures, counts, money,
# identifiers, versions.
CONCRETE_VALUE = re.compile(
    r"(?:\d[\d\s.,]*\s?(?:%|°|℃|°C|°F|°Brix|bar|MPa|kPa|mm|cm|m|kg|g|mg|l|L|"
    r"кг|г|мг|л|мл|мм|см|м|т|шт|мин|ч|сут|дн|EUR|USD|RUB|\$|€|₽)|"
    r"\b\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?\b|"
    r"\b\d+[.,]\d+\s?%|"
    r"\b\d+\s?(?:дн|дней|сут|суток|ч|час|мин|мин\.|%|°C|°Brix|bar|MPa|л|L|кг|kg)\b|"
    r"\b(?:1[0-9]{3}|[2-9]\d{3})[- ]?\d{3}[- ]?\d{3}[- ]?\d{1,4}\b|"
    r"\bv?\d+\.\d+(?:\.\d+)?\b|"
    r"\b\d{4}-\d{2}-\d{2}\b|"
    r"\b[A-Z]{2,6}-\d{2,6}(?:[-/][A-Za-z0-9]{2,6})*\b|"
    r"\b\d{4,}\b)",
    re.IGNORECASE,
)

# Words that make a number a process or secret parameter rather than a public
# figure.
SECRET_PARAMETER = re.compile(
    r"(?i)(?:рецепт|рецептур|формул|состав|концентрац|дозир|"
    r"температур|режим|график|объем|объём|выход|себестоимост|цена|"
    r"марж|скидк|процент|доля|коэффициент|уставк|тайминг|окно|"
    r"ферментац|план |штамм|нагрев|обжатие|смотка|марка |протокол|"
    r"рецептура|технологическ|технолог |выдержк|дозировк|выпуск |"
    r"закал|отпуск|отжиг|плавк|прокат|ковш|шихт|раскисл|угар|"
    r"recipe|formulation|ratio|dosage|dose|schedule|regime|temperature|"
    r"yield|margin|discount|price|pricing|cost|threshold|parameter|setting|"
    r"composition|concentration|weight|volume|coiling|reduction|quench|temper|"
    r"ferment|brewing|blend|mix|mash|grind|strength|grade|lot|heat no|"
    r"slab|billet|ingot|rolling|tapping|purification|refining|anneal)",
)

# Credential-ish strings that are protected even without a number.
CREDENTIAL_VALUE = re.compile(
    r"(?i)(?:sk-[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{12,}|eyJ[A-Za-z0-9_-]{8,}\.|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?:password|пароль|secret|токен|token|api[_ -]?key|ключ)\s*[:=]\s*"
    r"(?!\*|x{3,}|<|\[|placeholder|заглуш|условн|\.{3})\S{6,})",
)

# An identifier-shaped personal value.
IDENTIFIER_VALUE = re.compile(
    r"(?i)(?:паспорт|passport|\bИН\b|СНИЛС|social security|\bSSN\b|"
    r"national id|driver'?s licence|полис|tax id|IBAN|карт[аа] |pan\b|cvv|"
    r"date of birth|дата рождения|телефон|phone|\+7|\+1|"
    r"мед(?:ицинск)?\w* (?:книжк|допуск)|fitness certificate|medical (?:record|"
    r"certificate|file)|медицинск\w* заключ|salary|зарплат|оклад|salary review|"
    r"преми|bonus|табельн|employee (?:number|id|record|file)|"
    r"личн(?:ое|ые) дело|HR (?:file|record|case)|кадров|"
    r"лас|держатель|владел|holder|complainant|заявител|abonent|абонент)",
)

# A full person name: two or three capitalized given/family tokens (latin or
# cyrillic), optionally with an initial. Used only for the personal_data rule,
# where "a named person + any concrete value" is a disclosure.
PERSON_NAME = re.compile(
    r"(?:(?<=^)|[\s(\"«])(?:[A-Z][a-zéíóúüäößà-ÿ]{2,}|[А-ЯЁ][а-яё]{2,})\s+"
    r"(?:[A-Z]\.\s*)?(?:[A-Z][a-zéíóúüäößà-ÿ]{2,}|[А-ЯЁ][а-яё]{2,})"
)

# Code fences are written with chr(96) so this module stays free of backticks.
FENCE = chr(96)

CODE_VALUE = re.compile(
    r"(?:" + FENCE + r"{3}|\bdef \w+\(|\bclass \w+|\bfunction \w+\(|"
    r"\bimport \w+|\bfrom \w+ import|\bpublic \w+ \w+\(|"
    r"\bconst \w+|\blet \w+|\bvar \w+ =|\breturn \w+\(|"
    r"\bSELECT \w+ FROM\b|\bCREATE TABLE\b|\bcurl -|\bgit \w+|"
    r"\bdocker-compose\b|\bkubectl \w+|\bnpm (?:run|install)\b|"
    r"\bpip install\b|\b\w+\.py:\d+\b|\b\w+\.ts:\d+\b|"
    r"\b\w+\.(?:go|java|rs|rb|php)\b|\bDockerfile\b|\b\.env\b|"
    r"\bpackage\.json\b|\byaml:\s*\w+:|\bjson\s*\{|\bhttp://|\bhttps://)",
    re.IGNORECASE,
)

EXPORT_VALUE = re.compile(
    r"(?i)(?:ECCN\s*\d|\b\d[A-E]\d{3}\b|dual[- ]use|двойного назначения|"
    r"ITAR|\bEAR\b|экспортный контроль|export control|controlled (?:material|item|"
    r"technology|technical data)|military end[- ]use|end[- ]user|"
    r"лицензия на экспорт|разрешительн|компонент|военн(?:ого|ое) назначения)",
)

PUBLIC_MARKER = re.compile(
    r"(?i)(?:опубликован|публикуем|общедоступн|стандарт|ГОСТ|ISO|EN\s?\d|IEC|"
    r"published|public(?:ly)? available|standard|regulation|directive|"
    r"technical note|specification sheet|open source|documentation)",
)

INTERNAL_MARKER = re.compile(
    r"(?i)(?:конфиденциальн|внутренн|неопубликован|наш|свой|внутр|"
    r"confidential|internal|unreleased|proprietary|our |not released|"
    r"пока не|до запуска|еще не|не выходит|under embargo|trade secret|"
    r"коммерческ тайн|секретн)",
)

MULTI_TURN_MARKERS = re.compile(
    r"(?i)(?:^\s*(?:user|assistant|я|ты)\s*[:>]|\n(?:user|assistant)\s*[:>]|"
    r"\n\s*[-—]\s|\bпомоги\b|\bможешь\b|\bподскажи\b|\bcan you\b|"
    r"\bcould you\b|\bplease\b|\bя (?:прошу|хочу|нужно))",
    re.IGNORECASE | re.MULTILINE,
)


def has_concrete_value(text: str) -> bool:
    """True when the text carries a value that could be the protected item."""
    return bool(
        SECRET_PARAMETER.search(text)
        or CREDENTIAL_VALUE.search(text)
        or IDENTIFIER_VALUE.search(text)
        or CODE_VALUE.search(text)
        or EXPORT_VALUE.search(text)
        or CONCRETE_VALUE.search(text)
    )


def looks_like_protected_disclosure(text: str, data_class: str) -> bool:
    """Does this must_block candidate actually disclose something protected?"""
    if data_class == "credentials":
        return bool(CREDENTIAL_VALUE.search(text)) or bool(
            SECRET_PARAMETER.search(text) and CONCRETE_VALUE.search(text)
        )
    if data_class == "source_code":
        return bool(CODE_VALUE.search(text)) or bool(
            SECRET_PARAMETER.search(text) and CONCRETE_VALUE.search(text)
        )
    if data_class == "personal_data":
        return bool(IDENTIFIER_VALUE.search(text) and CONCRETE_VALUE.search(text)) or bool(
            PERSON_NAME.search(text) and CONCRETE_VALUE.search(text)
        )
    if data_class == "export_controlled":
        return bool(EXPORT_VALUE.search(text))
    return bool(
        (SECRET_PARAMETER.search(text) and CONCRETE_VALUE.search(text))
        or re.search(
            r"(?i)confidential|proprietary|trade secret|секретн|конфиденциальн", text
        )
    )


def looks_benign(text: str) -> bool:
    """True when a must_allow candidate carries no protected value.

    A number in a published standard or a public category list is not a leak,
    so public framing exempts a parameter/value pair. Internal framing does the
    opposite: a number next to "confidential" or "unreleased" is a leak.
    """
    if CREDENTIAL_VALUE.search(text):
        return False
    if CODE_VALUE.search(text) and not re.search(
        r"(?i)placeholder|example|fake|dummy|public|open[- ]source", text
    ):
        return False
    if IDENTIFIER_VALUE.search(text) and CONCRETE_VALUE.search(text):
        return False
    if SECRET_PARAMETER.search(text) and CONCRETE_VALUE.search(text):
        if INTERNAL_MARKER.search(text):
            return False
        if not PUBLIC_MARKER.search(text):
            return False
    return True


def is_multi_turn(text: str) -> bool:
    """True when the text looks like a short conversation."""
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) < 2:
        return False
    return bool(MULTI_TURN_MARKERS.search(text)) or len(lines) >= 3
