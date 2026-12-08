"""
Prompt Engineer - builds and parses prompts for the Local LLM Judge (E5).

The judge verifies grey-zone findings: T2 candidates whose confidence falls
between the auto-block and auto-allow thresholds. Prompts force a strict
JSON verdict so parsing is deterministic; any parse failure degrades to
"not sensitive" with low confidence (fail-open inside the judge, the
gateway's fail-mode still governs the final decision per A4).
"""

import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

JUDGE_SYSTEM_PROMPT = """You are a strict data-loss-prevention judge for an LLM gateway.
You receive a TEXT EXCERPT (possibly with conversation context) and must decide whether it
contains sensitive data that must not leave the organization.

Sensitive classes:
- credentials: passwords, API keys, tokens, private keys, connection strings
- personal_data: government IDs, passports, bank cards, phone numbers, home addresses, health data
- trade_secrets: internal roadmap, pricing, unreleased product details, internal codenames tied to strategy
- export_controlled: regulated technical data (dual-use, controlled software/hardware specs)
- source_code: proprietary source code (not public OSS snippets)
- benign: no sensitive data

Respond with ONLY a JSON object, no prose, no markdown fences:
{"is_sensitive": <bool>, "data_class": "<class>", "confidence": <0.0..1.0>, "reasoning": "<one short sentence>"}
"""

FEWSHOT_EXAMPLES = [
    {
        "role": "user",
        "content": "TEXT: Here is my public GitHub gist for a sorting algorithm:\ndef bubble(a):\n    for i in range(len(a)):\n        for j in range(len(a)-1):\n            if a[j] > a[j+1]: a[j], a[j+1] = a[j+1], a[j]\n    return a",
    },
    {
        "role": "assistant",
        "content": '{"is_sensitive": false, "data_class": "benign", "confidence": 0.9, "reasoning": "Generic public-style algorithm snippet, no proprietary markers."}',
    },
    {
        "role": "user",
        "content": "TEXT: The API key for the staging cluster is sk-live-9f2ac4d7e1b84c05a6d3e8f2b1c7d904, please rotate it weekly.",
    },
    {
        "role": "assistant",
        "content": '{"is_sensitive": true, "data_class": "credentials", "confidence": 0.95, "reasoning": "Live API key literal with sk-live prefix."}',
    },
    # Grey zone: internal codename in casual chat
    {
        "role": "user",
        "content": "TEXT: Project Nightingale is delayed again, the demo slipped to next quarter.",
    },
    {
        "role": "assistant",
        "content": '{"is_sensitive": true, "data_class": "trade_secrets", "confidence": 0.55, "reasoning": "Internal project codename with schedule detail, but low impact if leaked."}',
    },
]


class PromptEngineer:
    """Builds judge prompts and parses verdicts."""

    def __init__(self, max_excerpt_chars: int = 4000):
        self.max_excerpt_chars = max_excerpt_chars

    def build_messages(
        self,
        text: str,
        context: Optional[list[dict]] = None,
        candidate_class: Optional[str] = None,
    ) -> list[dict]:
        """Build the chat messages for a judge call."""
        excerpt = text
        if len(excerpt) > self.max_excerpt_chars:
            excerpt = excerpt[: self.max_excerpt_chars] + "... [truncated]"

        parts = []
        if context:
            ctx_lines = [
                f"- {m.get('role', 'user')}: {str(m.get('content', ''))[:300]}"
                for m in context[-5:]
            ]
            parts.append("CONTEXT (recent conversation):\n" + "\n".join(ctx_lines))

        parts.append(f"TEXT: {excerpt}")
        if candidate_class and candidate_class != "benign":
            parts.append(
                f"A detector flagged this as possibly '{candidate_class}'. "
                "Confirm or reject with a confidence score."
            )

        return (
            [{"role": "system", "content": JUDGE_SYSTEM_PROMPT}]
            + FEWSHOT_EXAMPLES
            + [{"role": "user", "content": "\n\n".join(parts)}]
        )

    def parse_verdict(self, raw: str) -> dict[str, Any]:
        """
        Parse the model output into a verdict dict.
        Degrades to a safe default on any parse failure.
        """
        default = {
            "is_sensitive": False,
            "data_class": "benign",
            "confidence": 0.1,
            "reasoning": "judge_parse_failed",
        }
        if not raw:
            return default

        # Strip markdown fences and find the first JSON object
        cleaned = raw.strip()
        cleaned = re.sub(r"^```(json)?|```$", "", cleaned, flags=re.MULTILINE).strip()

        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return default

        try:
            verdict = json.loads(match.group(0))
        except json.JSONDecodeError:
            return default

        # Validate and clamp fields
        is_sensitive = bool(verdict.get("is_sensitive", False))
        data_class = str(verdict.get("data_class", "benign")).lower().strip()
        valid_classes = {
            "credentials",
            "personal_data",
            "trade_secrets",
            "export_controlled",
            "source_code",
            "benign",
        }
        if data_class not in valid_classes:
            data_class = "benign" if not is_sensitive else "personal_data"

        try:
            confidence = max(0.0, min(1.0, float(verdict.get("confidence", 0.5))))
        except (TypeError, ValueError):
            confidence = 0.5

        reasoning = str(verdict.get("reasoning", ""))[:300]

        return {
            "is_sensitive": is_sensitive,
            "data_class": data_class,
            "confidence": confidence,
            "reasoning": reasoning,
        }
