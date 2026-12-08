#!/usr/bin/env python3
"""T1 Checksum Detector - Validate structured data with checksum algorithms."""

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
    spans: List[Tuple[int, int]]
    reason: str


class ChecksumDetector:
    """T1 checksum-based detector for IBAN, Luhn, INN validation."""

    def __init__(self):
        # IBAN patterns (RU, EN, DE, FR, etc.)
        self.iban_patterns = [
            r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b",  # Generic IBAN
            r"\bRU\d{20}\b",  # Russian IBAN
            r"\bDE\d{20}\b",  # German IBAN
            r"\bFR\d{20}\b",  # French IBAN
        ]

    def luhn_check(self, number: str) -> bool:
        """
        Perform Luhn algorithm checksum validation.

        Args:
            number: String of digits (may contain spaces)

        Returns:
            True if valid Luhn checksum
        """
        # Remove spaces and non-digit characters
        digits = [int(d) for d in re.sub(r"\D", "", number)]

        if not digits:
            return False

        # Double every second digit starting from the right
        for i in range(len(digits) - 2, -1, -2):
            doubled = digits[i] * 2
            if doubled > 9:
                doubled -= 9

        # Sum all digits
        total = sum(digits)

        # Valid if total is divisible by 10
        return total % 10 == 0

    def mod97_check(self, iban: str) -> bool:
        """
        Perform Modulo-97 checksum validation (IBAN standard).

        Args:
            iban: IBAN string

        Returns:
            True if valid Modulo-97 checksum
        """
        # Move first 4 characters to the end
        if len(iban) < 4:
            return False

        rest = iban[4:] + iban[:4]

        # Remove spaces
        rest = re.sub(r"\s+", "", rest)

        # Convert to integer
        try:
            value = int(rest)
        except ValueError:
            return False

        # Perform Modulo-97
        return value % 97 == 1

    def detect_iban(self, text: str) -> List[Finding]:
        """
        Detect and validate IBAN numbers.

        Args:
            text: Input text to scan

        Returns:
            List of valid IBAN findings
        """
        findings = []

        for pattern in self.iban_patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                iban = match.group(0)
                # Validate using Modulo-97
                if self.mod97_check(iban):
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class="iban",
                            confidence=0.95,  # Very high confidence for valid checksum
                            spans=[span],
                            reason=f"Valid IBAN checksum (Modulo-97)",
                        )
                    )

        return findings

    def detect_luhn(self, text: str) -> List[Finding]:
        """
        Detect and validate credit card numbers using Luhn algorithm.

        Args:
            text: Input text to scan

        Returns:
            List of valid Luhn numbers
        """
        findings = []

        # Find all digit sequences (typically 13-19 digits for cards)
        for match in re.finditer(r"\b\d{13,19}\b", text):
            number = match.group(0)
            # Check if it looks like a credit card (starts with common prefixes)
            # This is optional - can match any number of digits
            if self.luhn_check(number):
                span = (match.start(), match.end())
                findings.append(
                    Finding(
                        data_class="credit_card",
                        confidence=0.90,
                        spans=[span],
                        reason=f"Valid Luhn checksum",
                    )
                )

        return findings

    def detect_inn(self, text: str) -> List[Finding]:
        """
        Detect Russian INN (tax identification number).

        Args:
            text: Input text to scan

        Returns:
            List of valid INN findings
        """
        findings = []

        # INN patterns: 10 digits (legal) or 12 digits (individual)
        for match in re.finditer(r"\b\d{10}\b|\b\d{12}\b", text):
            inn = match.group(0)
            digits = [int(d) for d in inn]

            # Check for 10-digit INN
            if len(digits) == 10:
                # Checksum: sum of (digit * weight) % 11 == last digit
                weights = [2, 4, 10, 3, 5, 9, 4, 6, 8]
                checksum = sum(d * w for d, w in zip(digits[:-1], weights)) % 11
                if checksum == 10:
                    checksum = 0
                if checksum == digits[-1]:
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class="inn",
                            confidence=0.92,
                            spans=[span],
                            reason=f"Valid INN checksum",
                        )
                    )

            # Check for 12-digit INN
            elif len(digits) == 12:
                # Checksum 1
                weights1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
                checksum1 = sum(d * w for d, w in zip(digits[:-2], weights1)) % 11
                if checksum1 == 10:
                    checksum1 = 0
                if checksum1 != digits[-2]:
                    continue

                # Checksum 2
                weights2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
                checksum2 = sum(d * w for d, w in zip(digits[:-1], weights2)) % 11
                if checksum2 == 10:
                    checksum2 = 0
                if checksum2 == digits[-1]:
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class="inn",
                            confidence=0.92,
                            spans=[span],
                            reason=f"Valid INN checksum",
                        )
                    )

        return findings

    def detect(self, text: str) -> List[Finding]:
        """
        Detect structured data with checksum validation.

        Args:
            text: Input text to scan

        Returns:
            List of findings with valid checksums
        """
        findings = []

        # Detect IBAN
        findings.extend(self.detect_iban(text))

        # Detect Luhn (credit cards)
        findings.extend(self.detect_luhn(text))

        # Detect INN
        findings.extend(self.detect_inn(text))

        logger.info(f"Checksum detector found {len(findings)} findings in {len(text)} bytes")
        return findings


def get_detector() -> ChecksumDetector:
    """Get singleton detector instance."""
    return ChecksumDetector()
