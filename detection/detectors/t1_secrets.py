#!/usr/bin/env python3
"""T1 Secrets Detector - Detect high-entropy strings and known key prefixes."""

import math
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


class SecretsDetector:
    """T1 secrets detector using entropy and key prefix matching."""

    def __init__(self):
        # Known key prefixes for various services
        self.key_prefixes = {
            "aws_access_key": [
                r"\bAKIA[0-9A-Z]{16}\b",  # AWS Access Key
                r"\baws_access_key_id\s*[:=]\s*[A-Za-z0-9/+=]{20,}\b",  # Key with prefix
            ],
            "aws_secret_key": [
                r"\b[A-Za-z0-9/+=]{40}\b",  # AWS Secret Key (40 chars)
                r"\baws_secret_access_key\s*[:=]\s*[A-Za-z0-9/+=]{40}\b",
            ],
            "gcp_service_account": [
                r"\b[0-9]{1-2}\.projects\.[a-z0-9-]{1,63}\.apps\.googleusercontent\.com\b",
                r"\bgcp_service_account\s*[:=]\s*[a-z0-9_-]{20,}\b",
            ],
            "github_token": [
                r"\bghp_[a-zA-Z0-9]{36}\b",  # GitHub Personal Access Token
                r"\bgithub_pat_[a-zA-Z0-9]{22,}\b",
            ],
            "github_oauth": [
                r"\bgho_[a-zA-Z0-9]{36}\b",  # GitHub OAuth Token
            ],
            "api_key": [
                r"\bapi[_-]?key\s*[:=]\s*[a-zA-Z0-9_\-\.]{20,}\b",
                r"\bapi[_-]?key_[a-zA-Z0-9]{20,}\b",
            ],
            "bearer_token": [
                r"\bBearer\s+[a-zA-Z0-9_\-\.]{20,}\b",
                r"\bBearer\s+[a-zA-Z0-9_\-\.+/=]{30,}\b",
            ],
            "credentials": [
                # OpenAI-style keys: sk-... / sk-live-... / sk-proj-...
                r"\bsk-(?:live|proj|test)?-?[a-zA-Z0-9_\-]{16,}\b",
                # Slack tokens
                r"\bxox[bpars]-[a-zA-Z0-9\-]{10,}\b",
                # Explicit assignments: password: ..., secret = ..., token: ...
                r"\b(?:password|passwd|pwd|secret|token|api[_\- ]?key)\s*[:=]\s*\S{6,}",
            ],
        }

        # Minimum entropy threshold (bits per character)
        # 4.5 bits/char is a common threshold for detecting high-entropy strings
        self.min_entropy = 4.5

    def calculate_entropy(self, text: str) -> float:
        """
        Calculate Shannon entropy of a string.

        Args:
            text: Input string

        Returns:
            Entropy in bits per character
        """
        if not text:
            return 0.0

        # Count character frequencies
        length = len(text)
        counts = {}
        for char in text:
            counts[char] = counts.get(char, 0) + 1

        # Calculate entropy
        entropy = 0.0
        for count in counts.values():
            probability = count / length
            entropy -= probability * math.log2(probability)

        return entropy

    def detect_high_entropy(self, text: str) -> List[Finding]:
        """
        Detect high-entropy strings that could be secrets.

        Args:
            text: Input text to scan

        Returns:
            List of high-entropy findings
        """
        findings = []

        # Find all alphanumeric sequences (exclude spaces, punctuation, etc.)
        for match in re.finditer(r"[a-zA-Z0-9]{8,}", text):
            candidate = match.group(0)
            span = (match.start(), match.end())

            # Calculate entropy
            entropy = self.calculate_entropy(candidate)

            # Only flag if above threshold
            if entropy > self.min_entropy:
                findings.append(
                    Finding(
                        data_class="high_entropy",
                        confidence=min(
                            0.75, 0.5 + (entropy - self.min_entropy) * 0.1
                        ),  # Scale confidence
                        spans=[span],
                        reason=f"High entropy string ({entropy:.2f} bits/char)",
                    )
                )

        return findings

    def detect_key_prefixes(self, text: str) -> List[Finding]:
        """
        Detect known key prefixes for various services.

        Args:
            text: Input text to scan

        Returns:
            List of key prefix findings
        """
        findings = []

        for data_class, patterns in self.key_prefixes.items():
            for pattern in patterns:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    span = (match.start(), match.end())
                    findings.append(
                        Finding(
                            data_class=data_class,
                            confidence=0.80,
                            spans=[span],
                            reason=f"Detected {data_class} pattern",
                        )
                    )

        return findings

    def detect(self, text: str) -> List[Finding]:
        """
        Detect secrets using entropy and key prefix matching.

        Args:
            text: Input text to scan

        Returns:
            List of findings
        """
        findings = []

        # Detect high-entropy strings
        findings.extend(self.detect_high_entropy(text))

        # Detect known key prefixes
        findings.extend(self.detect_key_prefixes(text))

        logger.info(f"Secrets detector found {len(findings)} findings in {len(text)} bytes")
        return findings


def get_detector() -> SecretsDetector:
    """Get singleton detector instance."""
    return SecretsDetector()
