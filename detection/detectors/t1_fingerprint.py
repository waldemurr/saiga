#!/usr/bin/env python3
"""
Fingerprint Detector - SimHash implementation for known secrets.
Detects exact or near-exact matches against known sensitive documents.

C4 — Fingerprint Index:
- Algorithm: SimHash for efficiency
- Storage: PostgreSQL fingerprints table
- Detection: T1 checks against fingerprint index
- Performance: < 5ms fingerprint check
"""

import hashlib
import logging
import os
import time
from typing import List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

logger = logging.getLogger(__name__)

# SimHash parameters
DEFAULT_SIMHASH_SIZE = 64  # 64-bit SimHash
DEFAULT_THRESHOLD = 3  # Hamming distance threshold (90% similarity)

# Database connection string
DB_URL = os.getenv("FINGERPRINT_DB_URL", "postgresql://saiga:saiga@localhost:5432/saiga")

# Thread pool for concurrent fingerprint checks
executor = ThreadPoolExecutor(max_workers=4)


@dataclass
class Fingerprint:
    """Fingerprint entry from database."""

    id: str
    name: str
    content_hash: str
    simhash: str
    data_class: str
    tags: str
    created_at: str


class SimHash:
    """SimHash implementation for fast near-duplicate detection."""

    def __init__(self, size: int = DEFAULT_SIMHASH_SIZE):
        self.size = size

    def compute(self, text: str) -> str:
        """
        Compute SimHash for text.

        Args:
            text: Input text to fingerprint

        Returns:
            Hex-encoded SimHash string
        """
        # Initialize hash array
        hash_array = [0] * self.size

        # Process in 4-byte chunks (64-bit words)
        for i in range(0, len(text), 4):
            chunk = text[i : i + 4]
            if len(chunk) < 4:
                chunk = chunk.ljust(4, "\x00")

            # Hash the chunk
            hash_val = int.from_bytes(chunk.encode("utf-8"), byteorder="big")

            # Add to hash array
            for bit in range(self.size):
                if hash_val & (1 << bit):
                    hash_array[bit] += 1
                else:
                    hash_array[bit] -= 1

        # Convert to binary string
        simhash_bits = "".join(["1" if x >= 0 else "0" for x in hash_array])
        return format(int(simhash_bits, 2), f"0{self.size}x")

    def hamming_distance(self, hash1: str, hash2: str) -> int:
        """
        Compute Hamming distance between two SimHashes.

        Args:
            hash1: First SimHash
            hash2: Second SimHash

        Returns:
            Hamming distance (number of differing bits)
        """
        if len(hash1) != len(hash2):
            raise ValueError("Hashes must be same length")

        distance = 0
        for b1, b2 in zip(hash1, hash2):
            if b1 != b2:
                distance += 1

        return distance

    def similarity(self, hash1: str, hash2: str) -> float:
        """
        Compute similarity percentage between two SimHashes.

        Args:
            hash1: First SimHash
            hash2: Second SimHash

        Returns:
            Similarity percentage (0-1)
        """
        distance = self.hamming_distance(hash1, hash2)
        max_distance = len(hash1)
        similarity = 1 - (distance / max_distance)
        return similarity


class FingerprintDatabase:
    """Database interface for fingerprint management."""

    def __init__(self):
        self.engine = create_engine(DB_URL)
        self.Session = sessionmaker(bind=self.engine)
        self.simhash = SimHash()

    def get_connection(self):
        """Get database connection."""
        return self.Session()

    def insert_fingerprint(
        self, name: str, content: str, data_class: str, tags: str = ""
    ) -> Optional[Fingerprint]:
        """
        Insert a new fingerprint into database.

        Args:
            name: Fingerprint name
            content: Original content
            data_class: Data class (e.g., trade_secrets)
            tags: Optional tags

        Returns:
            Created fingerprint or None on error
        """
        try:
            session = self.Session()

            # Compute SimHash
            simhash = self.simhash.compute(content)
            content_hash = hashlib.sha256(content.encode()).hexdigest()

            # Insert into database
            query = text("""
                INSERT INTO fingerprints (id, name, content_hash, simhash, data_class, tags)
                VALUES (:id, :name, :content_hash, :simhash, :data_class, :tags)
                RETURNING id, name, content_hash, simhash, data_class, tags, created_at
            """)

            result = session.execute(
                query,
                {
                    "id": f"fp_{hashlib.sha256(name.encode()).hexdigest()[:16]}",
                    "name": name,
                    "content_hash": content_hash,
                    "simhash": simhash,
                    "data_class": data_class,
                    "tags": tags,
                },
            )

            fingerprint = result.fetchone()
            session.commit()

            if fingerprint:
                return Fingerprint(
                    id=fingerprint[0],
                    name=fingerprint[1],
                    content_hash=fingerprint[2],
                    simhash=fingerprint[3],
                    data_class=fingerprint[4],
                    tags=fingerprint[5],
                    created_at=fingerprint[6],
                )

            session.close()
            return None

        except Exception as e:
            logger.error(f"Error inserting fingerprint: {e}")
            return None

    def get_all_fingerprints(self) -> List[Fingerprint]:
        """Get all fingerprints from database."""
        try:
            session = self.Session()

            query = text("""
                SELECT id, name, content_hash, simhash, data_class, tags, created_at
                FROM fingerprints
                ORDER BY created_at DESC
            """)

            results = session.execute(query)
            fingerprints = [
                Fingerprint(
                    id=row[0],
                    name=row[1],
                    content_hash=row[2],
                    simhash=row[3],
                    data_class=row[4],
                    tags=row[5],
                    created_at=row[6],
                )
                for row in results
            ]

            session.close()
            return fingerprints

        except Exception as e:
            logger.error(f"Error getting fingerprints: {e}")
            return []

    def search_fingerprints(
        self, text: str, threshold: int = DEFAULT_THRESHOLD
    ) -> List[Tuple[Fingerprint, float]]:
        """
        Search for similar fingerprints in text.

        Args:
            text: Input text to search
            threshold: Hamming distance threshold

        Returns:
            List of (fingerprint, similarity) tuples
        """
        try:
            session = self.Session()

            # Compute SimHash for input text
            input_simhash = self.simhash.compute(text)

            # Search for similar fingerprints
            query = text("""
                SELECT id, name, content_hash, simhash, data_class, tags, created_at
                FROM fingerprints
                ORDER BY (
                    ABS(LENGTH(:simhash) - LENGTH(f.simhash)) +
                    SELECT COUNT(*)
                    FROM generate_series(1, LENGTH(:simhash)) AS i
                    WHERE SUBSTRING(:simhash, i, 1) != SUBSTRING(f.simhash, i, 1)
                ) ASC
                LIMIT 10
            """)

            results = session.execute(query, {"simhash": input_simhash})

            matches = []
            for row in results:
                simhash = row[3]
                similarity = self.similarity(input_simhash, simhash)

                if similarity >= (1 - (threshold / len(input_simhash))):
                    matches.append(
                        (
                            Fingerprint(
                                id=row[0],
                                name=row[1],
                                content_hash=row[2],
                                simhash=row[3],
                                data_class=row[4],
                                tags=row[5],
                                created_at=row[6],
                            ),
                            similarity,
                        )
                    )

            session.close()
            return matches

        except Exception as e:
            logger.error(f"Error searching fingerprints: {e}")
            return []


class FingerprintDetector:
    """Fingerprint detector for T1 pipeline."""

    def __init__(self, threshold: int = DEFAULT_THRESHOLD):
        self.db = FingerprintDatabase()
        self.threshold = threshold
        self.simhash = SimHash()
        self._cache = {}

    async def detect(self, text: str) -> List[dict]:
        """
        Detect fingerprints in text.

        Args:
            text: Input text to check

        Returns:
            List of detection findings
        """
        start_time = time.time()

        try:
            # Check cache first
            text_hash = hashlib.sha256(text.encode()).hexdigest()
            if text_hash in self._cache:
                return self._cache[text_hash]

            # Search fingerprints
            matches = self.db.search_fingerprints(text, self.threshold)

            findings = []
            for fingerprint, similarity in matches:
                # Determine action based on data class and threshold
                action = "block" if similarity >= 0.95 else "warn"

                finding = {
                    "id": f"fp_{fingerprint.id}",
                    "data_class": fingerprint.data_class,
                    "detector": "t1_fingerprint",
                    "detector_version": "1.0.0",
                    "confidence": float(similarity),
                    "reason": f"Matched fingerprint: {fingerprint.name} (similarity: {similarity:.2%})",
                    "evidence_ref": fingerprint.content_hash,
                    "spans": [{"start": 0, "end": len(text)}],
                }

                findings.append(finding)

            # Cache results
            self._cache[text_hash] = findings

            latency_ms = (time.time() - start_time) * 1000

            if findings:
                logger.info(
                    f"Fingerprint detection: {len(findings)} matches "
                    f"in {latency_ms:.1f}ms (threshold: {self.threshold})"
                )

            return findings

        except Exception as e:
            logger.error(f"Fingerprint detection error: {e}")
            return []


# Global detector instance
_detector_instance: Optional[FingerprintDetector] = None


def get_detector() -> FingerprintDetector:
    """Get or create fingerprint detector instance."""
    global _detector_instance
    if _detector_instance is None:
        threshold = int(os.getenv("FINGERPRINT_THRESHOLD", DEFAULT_THRESHOLD))
        _detector_instance = FingerprintDetector(threshold=threshold)
    return _detector_instance


# Test function
if __name__ == "__main__":
    # Initialize database
    db = FingerprintDatabase()

    # Test SimHash
    simhash = SimHash()
    text1 = "my secret formula is 42+42=84"
    text2 = "my secret formula is 42+42=84"

    hash1 = simhash.compute(text1)
    hash2 = simhash.compute(text2)
    distance = simhash.hamming_distance(hash1, hash2)
    similarity = simhash.similarity(hash1, hash2)

    print(f"Text 1: {text1}")
    print(f"Text 2: {text2}")
    print(f"Hash 1: {hash1}")
    print(f"Hash 2: {hash2}")
    print(f"Distance: {distance}")
    print(f"Similarity: {similarity:.2%}")

    # Insert test fingerprint
    fingerprint = db.insert_fingerprint(
        name="Test Formula",
        content="my secret formula is 42+42=84",
        data_class="trade_secrets",
        tags="test",
    )

    if fingerprint:
        print(f"Inserted fingerprint: {fingerprint.name}")

    # Search for matches
    matches = db.search_fingerprints("my secret formula is 42+42=84")
    print(f"Found {len(matches)} matches:")
    for fp, sim in matches:
        print(f"  - {fp.name}: {sim:.2%} similarity")
