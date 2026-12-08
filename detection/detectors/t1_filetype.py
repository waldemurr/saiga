#!/usr/bin/env python3
"""T1 File-Type Detector - Detect file types using magic byte sniffing."""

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


class FiletypeDetector:
    """T1 file-type detector using magic byte signatures."""

    def __init__(self):
        # Magic byte signatures for common file types
        # Format: (signature_bytes, file_type, confidence)
        self.magic_bytes = [
            # PDF
            (b"%PDF-", "pdf", 0.95),
            # ZIP archives
            (b"PK\x03\x04", "zip", 0.95),
            # JPEG
            (b"\xff\xd8\xff", "jpeg", 0.95),
            # PNG
            (b"\x89PNG\r\n\x1a\n", "png", 0.95),
            # GIF
            (b"GIF87a", "gif", 0.95),
            (b"GIF89a", "gif", 0.95),
            # TIFF (little endian)
            (b"II\x2a\x00", "tiff", 0.95),
            # TIFF (big endian)
            (b"MM\x00\x2a", "tiff", 0.95),
            # Word (DOC)
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "doc", 0.95),
            # Word (DOCX - ZIP container)
            (b"PK\x03\x04", "docx", 0.90),
            # Excel (XLS)
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "xls", 0.95),
            # Excel (XLSX - ZIP container)
            (b"PK\x03\x04", "xlsx", 0.90),
            # PowerPoint (PPT)
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ppt", 0.95),
            # PowerPoint (PPTX - ZIP container)
            (b"PK\x03\x04", "pptx", 0.90),
            # Executable (PE format)
            (b"MZ", "exe", 0.95),
            # ELF binary
            (b"\x7fELF", "elf", 0.95),
            # Archive (RAR)
            (b"Rar!\x1a\x07\x01", "rar", 0.95),
            # Archive (7z)
            (b"7z\xbc\xaf\x27\x1c", "7z", 0.95),
            # JSON
            (b"{\s*", "json", 0.85),
            # XML
            (b"<\?xml", "xml", 0.85),
            # Compressed (GZIP)
            (b"\x1f\x8b", "gzip", 0.95),
        ]

        # Maximum bytes to examine (magic byte signatures are usually < 32 bytes)
        self.max_bytes = 32

    def sniff_filetype(self, data: bytes) -> Tuple[str, float]:
        """
        Detect file type from magic bytes.

        Args:
            data: Binary data (first max_bytes examined)

        Returns:
            Tuple of (file_type, confidence)
        """
        if not data:
            return ("unknown", 0.0)

        # Check each magic byte signature
        for signature, file_type, confidence in self.magic_bytes:
            if data.startswith(signature):
                return (file_type, confidence)

        return ("unknown", 0.0)

    def detect_filetype(self, text: str) -> List[Finding]:
        """
        Detect file type from text content (assumes text contains binary data).

        Args:
            text: Input text to scan

        Returns:
            List of file type findings
        """
        findings = []

        # Convert text to bytes (UTF-8 encoded)
        try:
            data = text.encode("utf-8")[: self.max_bytes]
        except UnicodeEncodeError:
            # If encoding fails, try latin-1
            data = text.encode("latin-1")[: self.max_bytes]

        # Sniff file type
        file_type, confidence = self.sniff_filetype(data)

        if file_type != "unknown":
            # Create a finding covering the entire text (since we don't know exact span)
            span = (0, len(text))
            findings.append(
                Finding(
                    data_class=file_type,
                    confidence=confidence,
                    spans=[span],
                    reason=f"Detected file type: {file_type} (magic byte signature)",
                )
            )

        return findings

    def detect(self, text: str) -> List[Finding]:
        """
        Detect file types in text content.

        Args:
            text: Input text to scan

        Returns:
            List of findings
        """
        findings = []

        # Detect file type
        findings.extend(self.detect_filetype(text))

        logger.info(f"Filetype detector found {len(findings)} findings in {len(text)} bytes")
        return findings


def get_detector() -> FiletypeDetector:
    """Get singleton detector instance."""
    return FiletypeDetector()
