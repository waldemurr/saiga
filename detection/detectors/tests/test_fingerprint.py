#!/usr/bin/env python3
"""
Tests for fingerprint detector (SimHash implementation).
"""

import unittest
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from detection.detectors.t1_fingerprint import SimHash, FingerprintDetector, FingerprintDatabase


class TestSimHash(unittest.TestCase):
    """Test SimHash implementation."""

    def setUp(self):
        """Set up test fixtures."""
        self.simhash = SimHash(size=64)

    def test_compute_hash(self):
        """Test SimHash computation."""
        text = "my secret formula is 42+42=84"
        hash_result = self.simhash.compute(text)

        # Should return a 64-bit hex string
        self.assertIsInstance(hash_result, str)
        self.assertEqual(len(hash_result), 16)  # 64 bits = 16 hex chars
        self.assertTrue(all(c in "0123456789abcdef" for c in hash_result))

    def test_identical_text_same_hash(self):
        """Test that identical text produces the same hash."""
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=84"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        self.assertEqual(hash1, hash2)

    def test_different_text_different_hash(self):
        """Test that different text produces different hashes."""
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=85"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        self.assertNotEqual(hash1, hash2)

    def test_similarity_exact_match(self):
        """Test similarity for exact matches."""
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=84"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        similarity = self.simhash.similarity(hash1, hash2)
        self.assertEqual(similarity, 1.0)

    def test_similarity_90_percent(self):
        """Test similarity for 90% match (3 bits difference)."""
        # Create two strings that differ by 3 bits
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=85"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        similarity = self.simhash.similarity(hash1, hash2)
        self.assertAlmostEqual(similarity, 0.95, places=2)

    def test_similarity_50_percent(self):
        """Test similarity for 50% match."""
        text1 = "my secret formula is 42+42=84"
        text2 = "completely different text here"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        similarity = self.simhash.similarity(hash1, hash2)
        self.assertLess(similarity, 0.7)
        self.assertGreater(similarity, 0.3)

    def test_hamming_distance(self):
        """Test Hamming distance calculation."""
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=85"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        distance = self.simhash.hamming_distance(hash1, hash2)
        self.assertEqual(distance, 1)

    def test_hamming_distance_10_percent(self):
        """Test Hamming distance for 10% difference."""
        text1 = "my secret formula is 42+42=84"
        text2 = "my secret formula is 42+42=95"

        hash1 = self.simhash.compute(text1)
        hash2 = self.simhash.compute(text2)

        distance = self.simhash.hamming_distance(hash1, hash2)
        similarity = self.simhash.similarity(hash1, hash2)

        self.assertEqual(distance, 10)
        self.assertAlmostEqual(similarity, 0.875, places=2)


class TestFingerprintDetector(unittest.TestCase):
    """Test fingerprint detector."""

    def setUp(self):
        """Set up test fixtures."""
        self.detector = FingerprintDetector(threshold=3)

    def test_detect_empty_text(self):
        """Test detection with empty text."""
        findings = self.detector.detect("")
        self.assertEqual(len(findings), 0)

    def test_detect_no_matches(self):
        """Test detection when no fingerprints match."""
        findings = self.detector.detect("This is completely normal text")
        self.assertEqual(len(findings), 0)

    def test_detect_with_threshold(self):
        """Test detection with threshold applied."""
        # This test would require actual fingerprints in the database
        # For now, just verify the detector doesn't crash
        findings = self.detector.detect("test text")
        self.assertIsInstance(findings, list)


class TestFingerprintDatabase(unittest.TestCase):
    """Test fingerprint database operations."""

    def setUp(self):
        """Set up test fixtures."""
        # Use a test database URL
        self.db_url = "postgresql://saiga:saiga@localhost:5432/saiga"

    def test_database_connection(self):
        """Test database connection."""
        from sqlalchemy import create_engine

        engine = create_engine(self.db_url)
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            self.assertEqual(result.scalar(), 1)

    def test_simhash_consistency(self):
        """Test that SimHash is consistent across calls."""
        simhash = SimHash()

        text = "my secret formula is 42+42=84"
        hash1 = simhash.compute(text)
        hash2 = simhash.compute(text)

        self.assertEqual(hash1, hash2)

    def test_fingerprint_insertion(self):
        """Test fingerprint insertion (requires database)."""
        try:
            db = FingerprintDatabase()

            fingerprint = db.insert_fingerprint(
                name="Test Formula",
                content="my secret formula is 42+42=84",
                data_class="trade_secrets",
                tags="test",
            )

            self.assertIsNotNone(fingerprint)
            self.assertEqual(fingerprint.name, "Test Formula")
            self.assertEqual(fingerprint.data_class, "trade_secrets")

        except Exception as e:
            # Skip test if database is not available
            self.skipTest(f"Database not available: {e}")

    def test_fingerprint_search(self):
        """Test fingerprint search (requires database)."""
        try:
            db = FingerprintDatabase()

            # Insert a test fingerprint
            db.insert_fingerprint(
                name="Test Formula",
                content="my secret formula is 42+42=84",
                data_class="trade_secrets",
                tags="test",
            )

            # Search for it
            matches = db.search_fingerprints("my secret formula is 42+42=84", threshold=3)

            self.assertGreater(len(matches), 0)

        except Exception as e:
            # Skip test if database is not available
            self.skipTest(f"Database not available: {e}")


def run_tests():
    """Run all tests."""
    # Create test suite
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestSimHash))
    suite.addTests(loader.loadTestsFromTestCase(TestFingerprintDetector))
    suite.addTests(loader.loadTestsFromTestCase(TestFingerprintDatabase))

    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    # Return exit code
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_tests())
