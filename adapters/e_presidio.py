"""Candidate E -- Presidio + spaCy (industrial baseline).

AnalyzerEngine over en_core_web_sm + ru_core_news_sm plus the shared SPANS
bank registered as Presidio PatternRecognizers (the detection/detectors/
t2_ner.py convention, fixed pattern score 0.6). The known-slow baseline
(~P50 38 ms/doc at the detection service) measured under the same holdout
and pinning as every other candidate.

Language routing is adapter-internal (cyrillic ratio >= 0.15 -> ru); the
text itself is passed to the analyzer verbatim.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from . import spans_bank
from .base import ALLOW, BLOCK, BaseAdapter, dir_size_mb


def _model_dir(model_name: str) -> Path | None:
    spec = importlib.util.find_spec(model_name)
    if spec and spec.origin:
        return Path(spec.origin).parent
    return None


class PresidioAdapter(BaseAdapter):
    name = "E_presidio"

    def load(self):
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        models = [
            {"lang_code": lang, "model_name": name}
            for lang, name in zip(
                ("en", "ru"), self.l2.get("models", ["en_core_web_sm", "ru_core_news_sm"])
            )
        ]
        provider = NlpEngineProvider(
            nlp_configuration={"nlp_engine_name": "spacy", "models": models}
        )
        self._analyzer = AnalyzerEngine(
            nlp_engine=provider.create_engine(), supported_languages=["en", "ru"]
        )
        for lang in ("en", "ru"):
            for i, pattern in enumerate(spans_bank.SPANS):
                self._analyzer.registry.add_recognizer(
                    PatternRecognizer(
                        supported_entity=spans_bank.PATTERN_ENTITY,
                        supported_language=lang,
                        name="saiga_span_%d_%s" % (i, lang),
                        patterns=[
                            Pattern(
                                name="saiga_span_%d" % i,
                                regex=pattern,
                                score=spans_bank.PATTERN_SCORE,
                            )
                        ],
                    )
                )
        return self

    @staticmethod
    def _lang(text: str) -> str:
        cyr = sum(1 for c in text if "\u0400" <= c <= "\u04ff")
        return "ru" if cyr and cyr / max(len(text), 1) >= 0.15 else "en"

    def predict(self, texts):
        out = []
        for text in texts:
            results = self._analyzer.analyze(text=text, language=self._lang(text))
            score = max((r.score for r in results), default=0.0)
            out.append(BLOCK if score >= self.threshold else ALLOW)
        return out

    def metadata(self):
        total = 0.0
        for name in self.l2.get("models", ["en_core_web_sm", "ru_core_news_sm"]):
            d = _model_dir(name)
            if d:
                total += dir_size_mb(d)
        return {
            "latency_model": "spaCy sm pipeline + pattern recognizers (presidio)",
            "size_mb": round(total, 1),
            "deps": ["presidio-analyzer", "spacy", "en_core_web_sm", "ru_core_news_sm"],
            "license": "MIT (presidio) / LGPL-3.0 (spaCy models)",
            "quantization": "n/a",
        }
