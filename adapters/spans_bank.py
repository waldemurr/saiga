"""Weak regex-span bank shared by the layer-2 candidates.

Ported verbatim (same patterns, same semantics) from the legacy layer-3
NerWeakTagRunner (scripts/compare_l3.py), so candidate A measures the
existing statistical baseline rather than a new one. The same bank is the
weak-supervision source for the token taggers (A, C) and the distillation
teacher labels (F), and is registered as Presidio PatternRecognizers in E.

NOTE: the bank labels candidate INPUTS only during fit (train split) --
holdout text is passed to adapters verbatim (fairness rule, ADR-009).
"""

import re

SPANS = [
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",  # emails
    r"(?:\+1[-. ]?)?555-01\d{2}\b|\b\d{3}-\d{2}-\d{4}\b",  # reserved phones / ssn-like
    r"\b(?:4\d{3}|5[1-5]\d{3}|6011)[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b",  # cards
    r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,26}\b",  # IBAN-ish
    r"\b(?:sk|pk|ghp|gho|xoxb|AKIA)[A-Za-z0-9_-]{16,}\b",  # token-shaped
    r"(?:password|passwd|pwd|token|secret|api[_-]?key|пароль|токен|ключ)\s*[:=]\s*\S+",
    r"(?:def |class |function |import |SELECT .+ FROM|git@|ssh-rsa)",  # code-ish
]

# Fixed confidence for E's Presidio PatternRecognizers (pinned pre-run).
PATTERN_SCORE = 0.6
PATTERN_ENTITY = "SAIGA_VALUE"


def char_spans(text: str) -> list:
    """Non-overlapping regex hits as (start, end) char offsets."""
    spans = []
    for pattern in SPANS:
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            spans.append((m.start(), m.end()))
    return spans


def tokens(text: str) -> list:
    """[(token, start_offset), ...] over whitespace runs."""
    return [(m.group(0), m.start()) for m in re.finditer(r"\S+", text)]


def token_labels(text: str) -> list:
    """0/1 per whitespace token: 1 = token inside a weak span."""
    spans = char_spans(text)
    return [1 if any(s <= pos < e for s, e in spans) else 0 for _, pos in tokens(text)]


def word_tokenize(text: str) -> list:
    """F_distill vocabulary tokenizer (surface words + punctuation)."""
    return re.findall(r"\w+|[^\w\s]", text.lower())
