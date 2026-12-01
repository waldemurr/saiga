"""
T2 Data-Class Classifier (D1, B4) - DistilBERT multi-label text classifier.

Classifies whole messages into SAIGA data classes with calibrated
confidence. Used for grey-zone texts that regex/NER detectors miss:
implicit disclosures, internal codenames, aggregate personal data.

The model is lazy-loaded (C2 budget) and degrades to "no findings" on
any failure, in line with fail-mode A4. Fine-tuning lives in
corpus/fine_tune_classifier.py.
"""

import logging
import os
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CLASSIFIER_VERSION = "d1-1.0.0"

# SAIGA taxonomy -> classifier labels
DATA_CLASSES = [
    "credentials",
    "personal_data",
    "trade_secrets",
    "export_controlled",
    "source_code",
]

# Confidence at or above this is considered confirmed by the classifier
CONFIRM_THRESHOLD = float(os.getenv("T2_CLASSIFIER_THRESHOLD", "0.55"))


class T2Classifier:
    """DistilBERT multi-label classifier for data classes."""

    def __init__(self, model_path: Optional[str] = None):
        self.model_path = (
            model_path
            or os.getenv("T2_CLASSIFIER_MODEL_PATH", "corpus/models/t2_classifier")
        )
        self._model = None
        self._tokenizer = None
        self._load_time: Optional[float] = None
        self._load_failed = False

    @property
    def available(self) -> bool:
        return self._model is not None

    def _try_load(self) -> bool:
        """Load model once; a missing model keeps the detector in passthrough mode."""
        if self._model is not None or self._load_failed:
            return self._model is not None

        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            start = time.time()
            if not os.path.isdir(self.model_path):
                logger.warning(
                    f"T2 classifier model not found at {self.model_path}; "
                    "classifier runs in passthrough mode (no findings)."
                )
                self._load_failed = True
                return False

            self._tokenizer = AutoTokenizer.from_pretrained(self.model_path)
            self._model = AutoModelForSequenceClassification.from_pretrained(
                self.model_path
            )
            self._model.eval()
            self._labels = list(self._model.config.id2label.values())
            self._load_time = time.time() - start
            logger.info(
                f"T2 classifier loaded in {self._load_time:.1f}s "
                f"from {self.model_path} (labels: {self._labels})"
            )
            return True
        except Exception as e:
            logger.error(f"T2 classifier load failed (passthrough mode): {e}")
            self._load_failed = True
            return False

    def classify(self, text: str, max_chars: int = 4000) -> List[Dict[str, Any]]:
        """
        Classify text; returns raw scores per class.

        Returns list of {data_class, confidence} sorted by confidence desc.
        """
        if not self._try_load():
            return []

        excerpt = text[:max_chars]
        try:
            import torch

            inputs = self._tokenizer(
                excerpt,
                return_tensors="pt",
                truncation=True,
                max_length=512,
            )
            with torch.no_grad():
                logits = self._model(**inputs).logits
            probs = torch.sigmoid(logits)[0].tolist()  # multi-label

            scores = [
                {"data_class": label, "confidence": float(p)}
                for label, p in zip(self._labels, probs)
            ]
            scores.sort(key=lambda x: x["confidence"], reverse=True)
            return scores
        except Exception as e:
            logger.error(f"T2 classification error: {e}")
            return []

    def detect(self, text: str) -> List[Dict[str, Any]]:
        """
        Detect findings: classes at or above CONFIRM_THRESHOLD.

        Findings are detector-local dicts; the server normalizes them
        into contract Findings with tier=T2.
        """
        scores = self.classify(text)
        return [
            {
                "data_class": s["data_class"],
                "confidence": s["confidence"],
                "detector_id": "t2_classifier",
                "reason": f"DistilBERT classifier score {s['confidence']:.2f} >= {CONFIRM_THRESHOLD}",
            }
            for s in scores
            if s["confidence"] >= CONFIRM_THRESHOLD
        ]


_classifier: Optional[T2Classifier] = None


def get_classifier() -> T2Classifier:
    """Singleton accessor."""
    global _classifier
    if _classifier is None:
        _classifier = T2Classifier()
    return _classifier
