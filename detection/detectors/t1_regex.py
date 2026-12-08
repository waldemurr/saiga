#!/usr/bin/env python3
"""T1 Regex Detector - Detect structured personal data in text (RU/EN)."""

import re
import logging
from typing import List, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Finding:
    """Detection finding."""

    data_class: str
    confidence: float
    spans: List[Tuple[int, int]]  # (start, end) positions
    reason: str


class RegexDetector:
    """T1 regex-based detector."""

    def __init__(self):
        # Russian personal data patterns
        self.ru_patterns = {
            "passport": [
                # Russian passport: 10 digits
                r"\b\d{10}\b",
                # International passport: 9 letters + 7 digits
                r"\b[A-Z]{2}\d{7}\b",
            ],
            "inn": [
                # Russian INN (10 digits for legal, 12 digits for individual)
                r"\b\d{10}\b",
                r"\b\d{12}\b",
            ],
            "snils": [
                # Russian SNILS: 3 digits + 2 digits + 3 digits + 2 digits + 1 digit
                r"\b\d{3}\s?\d{2}\s?\d{3}\s?\d{2}\s?\d\b",
            ],
            "phone_ru": [
                # Russian phone numbers
                r"\b(7|8)\s?\(?\d{3}\)?\s?\d{3}\s?\d{2}\s?\d{2}\b",
                r"\b(7|8)\s?\d{3}\s?\d{3}\s?\d{2}\s?\d{2}\b",
                r"\b\+7\s?\(?\d{3}\)?\s?\d{3}\s?\d{2}\s?\d{2}\b",
            ],
            "email": [
                r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
            ],
        }

        # English personal data patterns
        self.en_patterns = {
            "passport": [
                # US SSN: 3 digits-2 digits-4 digits
                r"\b\d{3}-\d{2}-\d{4}\b",
                # US passport: 9 digits
                r"\b\d{9}\b",
            ],
            "phone_en": [
                # US phone numbers
                r"\b\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b",
                r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b",
            ],
            "email": [
                r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
            ],
        }

    def detect(self, text: str) -> List[Finding]:
        """
        Detect sensitive personal data using regex patterns.

        Args:
            text: Input text to scan

        Returns:
            List of findings with spans
        """
        findings = []

        # Detect Russian patterns
        for data_class, pattern_list in self.ru_patterns.items():
            for pattern in pattern_list:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class=data_class,
                            confidence=0.85,  # High confidence for regex patterns
                            spans=[span],
                            reason=f"Regex pattern matched: {pattern}",
                        )
                    )

        # Detect English patterns
        for data_class, pattern_list in self.en_patterns.items():
            for pattern in pattern_list:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class=data_class,
                            confidence=0.85,
                            spans=[span],
                            reason=f"Regex pattern matched: {pattern}",
                        )
                    )

        logger.info(f"Regex detector found {len(findings)} findings in {len(text)} bytes")
        return findings

    def merge_findings(self, findings: List[Finding]) -> List[Finding]:
        """
        Merge overlapping/spacious findings and assign highest confidence.

        Args:
            findings: List of raw findings

        Returns:
            List of merged findings
        """
        if not findings:
            return []

        # Sort by start position
        sorted_findings = sorted(findings, key=lambda f: min(s for s, e in f.spans))

        merged = []
        current = sorted_findings[0]

        for next_finding in sorted_findings[1:]:
            # Check if spans overlap or are close
            current_spans = current.spans
            next_spans = next_finding.spans

            # Check if any span overlaps with any span in next finding
            overlaps = False
            for cs, ce in current_spans:
                for ns, ne in next_spans:
                    if not (ce <= ns or cs >= ne):
                        overlaps = True
                        break
                if overlaps:
                    break

            if overlaps:
                # Merge spans
                all_spans = current.spans + next_finding.spans
                merged_spans = []
                for s, e in all_spans:
                    if not merged_spans:
                        merged_spans.append([s, e])
                    else:
                        last_start, last_end = merged_spans[-1]
                        if s <= last_end:
                            # Merge with previous span
                            merged_spans[-1] = [last_start, max(last_end, e)]
                        else:
                            merged_spans.append([s, e])

                # Convert to tuples
                merged_spans = [(s, e) for s, e in merged_spans]

                # Merge findings (take max confidence)
                current = Finding(
                    data_class=current.data_class,  # Keep first data class
                    confidence=max(current.confidence, next_finding.confidence),
                    spans=merged_spans,
                    reason=f"Merged: {current.reason} + {next_finding.reason}",
                )
            else:
                merged.append(current)
                current = next_finding

        merged.append(current)
        return merged


def get_detector() -> RegexDetector:
    """Get singleton detector instance."""
    return RegexDetector()
