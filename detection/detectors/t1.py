#!/usr/bin/env python3
"""T1 Detector stub - returns no findings for now."""

import logging
from typing import List

logger = logging.getLogger(__name__)


class Finding:
    """Simple finding class for corpus gate."""

    def __init__(self, data_class: str, confidence: float):
        self.data_class = data_class
        self.confidence = confidence


class T1Detector:
    """T1 detection stub - no actual detection implemented."""

    def detect(self, text: str) -> List[Finding]:
        """
        Detect sensitive content in text (stub).

        In real implementation, this would:
        1. Run regex with checksums (IBAN, Luhn, national IDs)
        2. Run secret scanners (key formats + entropy)
        3. Run file-type checks
        4. Run exact-data matching

        Args:
            text: Text to detect

        Returns:
            List of findings (empty for now)
        """
        logger.info(f"T1 detection stub: {len(text)} bytes")
        return []

    def detect_batch(self, texts: List[str]) -> List[List[Finding]]:
        """Detect sensitive content in multiple texts."""
        return [self.detect(text) for text in texts]
