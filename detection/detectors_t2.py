#!/usr/bin/env python3
"""T2 Detector stub - returns not_implemented error."""

import logging
from typing import List

logger = logging.getLogger(__name__)


class Finding:
    """Simple finding class for corpus gate."""

    def __init__(self, data_class: str, confidence: float):
        self.data_class = data_class
        self.confidence = confidence


class T2DetectorStub:
    """T2 detection stub - returns not_implemented error."""

    def detect(self, text: str) -> List[Finding]:
        """
        Detect sensitive content in text (stub).

        T2 is currently a stub returning not_implemented.
        Per A4, gateway must handle this as fail-mode, not crash.

        In real implementation, this would:
        1. Run GLiNER for multilingual NER
        2. Run data-class classifier
        3. Run Presidio custom recognizers

        Args:
            text: Text to detect

        Returns:
            List of findings (empty for now)
        """
        logger.info(f"T2 detection stub: {len(text)} bytes")
        return []

    def detect_batch(self, texts: List[str]) -> List[List[Finding]]:
        """Detect sensitive content in multiple texts."""
        return [self.detect(text) for text in texts]
