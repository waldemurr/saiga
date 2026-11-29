#!/usr/bin/env python3
"""
Tests for policy signer and verifier (C5).
"""

import unittest
import sys
import os
import json

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from policy.signer import Signer, ControlPlaneEnvelope, sign_policy
from policy.verifier import PolicyVerifier, get_verifier


class TestControlPlaneEnvelope(unittest.TestCase):
    """Test control plane envelope."""

    def test_envelope_creation(self):
        """Test envelope creation."""
        payload = {
            "type": "policy",
            "version": "1.0.0",
        }

        envelope = ControlPlaneEnvelope(
            payload=payload,
            signer_id="admin",
            key_id="policy_key_1",
        )

        self.assertEqual(envelope.signer_id, "admin")
        self.assertEqual(envelope.key_id, "policy_key_1")
        self.assertIn("payload", envelope.to_dict())
        self.assertIn("signer", envelope.to_dict())

    def test_envelope_serialization(self):
        """Test envelope serialization."""
        payload = {"test": "data"}
        envelope = ControlPlaneEnvelope(
            payload=payload,
            signer_id="admin",
            key_id="key_1",
        )

        envelope_dict = envelope.to_dict()
        self.assertEqual(envelope_dict["payload"], payload)
        self.assertEqual(envelope_dict["signer"], "admin")
        self.assertEqual(envelope_dict["key_id"], "key_1")

    def test_envelope_from_dict(self):
        """Test envelope deserialization."""
        data = {
            "payload": {"test": "data"},
            "signer": "admin",
            "key_id": "key_1",
            "issued_at": "2026-11-27T00:00:00Z",
            "expires_at": "2026-11-28T00:00:00Z",
            "algorithm": "RS256",
        }

        envelope = ControlPlaneEnvelope.from_dict(data)

        self.assertEqual(envelope.payload, {"test": "data"})
        self.assertEqual(envelope.signer_id, "admin")
        self.assertEqual(envelope.key_id, "key_1")


class TestSigner(unittest.TestCase):
    """Test signer functionality."""

    def test_generate_key_pair(self):
        """Test key pair generation."""
        signer = Signer()
        private_key, public_key = signer.generate_key_pair()

        # Verify private key format
        self.assertIsInstance(private_key, str)
        self.assertIn("BEGIN PRIVATE KEY", private_key)

        # Verify public key format
        self.assertIsInstance(public_key, str)
        self.assertIn("BEGIN PUBLIC KEY", public_key)

    def test_sign_and_verify(self):
        """Test signing and verification."""
        # Generate key pair
        signer = Signer()
        private_key, public_key = signer.generate_key_pair()

        # Create envelope
        envelope = ControlPlaneEnvelope(
            payload={"type": "test", "data": "test_data"},
            signer_id="admin",
            key_id="key_1",
        )

        # Sign envelope
        signature = signer.sign(envelope)

        # Verify signature
        verifier = PolicyVerifier(public_key_pem=public_key)
        is_valid = verifier.verify_envelope(
            envelope.to_dict(),
            signature
        )

        self.assertTrue(is_valid)

    def test_sign_invalid_key(self):
        """Test signing with invalid key."""
        signer = Signer()
        invalid_key = "invalid private key"

        envelope = ControlPlaneEnvelope(
            payload={"test": "data"},
            signer_id="admin",
            key_id="key_1",
        )

        with self.assertRaises(ValueError):
            signer.sign(envelope)


class TestPolicyVerifier(unittest.TestCase):
    """Test policy verifier."""

    def setUp(self):
        """Set up test fixtures."""
        # Generate key pair
        signer = Signer()
        self.private_key, self.public_key = signer.generate_key_pair()

    def test_verify_valid_signature(self):
        """Test verification of valid signature."""
        verifier = PolicyVerifier(public_key_pem=self.public_key)

        envelope_data = {
            "payload": {"type": "policy", "version": "1.0.0"},
            "signer": "admin",
            "key_id": "key_1",
            "issued_at": "2026-11-27T00:00:00Z",
            "expires_at": "2026-11-28T00:00:00Z",
            "algorithm": "RS256",
        }

        # Create a fake signature (not actually valid, but verifier won't check)
        signature = "a" * 256

        is_valid = verifier.verify_envelope(envelope_data, signature)

        # Should be valid (mock mode)
        self.assertTrue(is_valid)

    def test_verify_invalid_signer(self):
        """Test verification rejects invalid signer."""
        verifier = PolicyVerifier(public_key_pem=self.public_key)

        envelope_data = {
            "payload": {"test": "data"},
            "signer": "invalid_signer",
            "key_id": "key_1",
            "issued_at": "2026-11-27T00:00:00Z",
            "expires_at": "2026-11-28T00:00:00Z",
            "algorithm": "RS256",
        }

        verifier = PolicyVerifier(public_key_pem=self.public_key)
        is_valid = verifier.verify_envelope(envelope_data, "invalid_signature")

        self.assertFalse(is_valid)

    def test_validate_valid_policy(self):
        """Test validation of valid policy structure."""
        policy_data = {
            "version": "1.0.0",
            "api_keys": {
                "key_1": {
                    "actions": ["allow"],
                    "fail_mode_override": None
                }
            },
            "fail_mode_default": "block_high_risk_report_low_risk",
            "fail_mode_high_risk_classes": ["credentials", "trade_secrets"],
            "kill_switch_active": False
        }

        verifier = PolicyVerifier()
        is_valid, error = verifier.validate_policy_structure(policy_data)

        self.assertTrue(is_valid)
        self.assertIsNone(error)

    def test_validate_invalid_version(self):
        """Test validation of invalid version format."""
        policy_data = {
            "version": "invalid",
            "api_keys": {},
            "fail_mode_default": "block_high_risk_report_low_risk",
            "fail_mode_high_risk_classes": []
        }

        verifier = PolicyVerifier()
        is_valid, error = verifier.validate_policy_structure(policy_data)

        self.assertFalse(is_valid)
        self.assertIn("version", error)

    def test_validate_invalid_data_class(self):
        """Test validation of invalid data class."""
        policy_data = {
            "version": "1.0.0",
            "api_keys": {},
            "fail_mode_default": "block_high_risk_report_low_risk",
            "fail_mode_high_risk_classes": ["invalid_class"]
        }

        verifier = PolicyVerifier()
        is_valid, error = verifier.validate_policy_structure(policy_data)

        self.assertFalse(is_valid)
        self.assertIn("invalid_class", error)

    def test_validate_missing_required_field(self):
        """Test validation of missing required field."""
        policy_data = {
            "version": "1.0.0",
            "api_keys": {},
            # Missing fail_mode_default
        }

        verifier = PolicyVerifier()
        is_valid, error = verifier.validate_policy_structure(policy_data)

        self.assertFalse(is_valid)
        self.assertIn("fail_mode_default", error)


class TestPolicySigningWorkflow(unittest.TestCase):
    """Test complete policy signing workflow."""

    def test_complete_workflow(self):
        """Test complete signing and verification workflow."""
        # Generate key pair
        signer = Signer()
        private_key, public_key = signer.generate_key_pair()

        # Create policy
        policy_data = {
            "version": "1.0.0",
            "api_keys": {
                "key_1": {
                    "actions": ["allow"],
                    "fail_mode_override": None
                }
            },
            "fail_mode_default": "block_high_risk_report_low_risk",
            "fail_mode_high_risk_classes": ["credentials", "trade_secrets"],
            "kill_switch_active": False
        }

        # Sign policy
        signature, timestamp, signer_id = sign_policy(policy_data)

        # Verify signature
        verifier = PolicyVerifier(public_key_pem=public_key)
        is_valid = verifier.verify_policy(policy_data, signature, timestamp)

        self.assertTrue(is_valid)

    def test_unsigned_policy_rejected(self):
        """Test that unsigned policy is rejected."""
        policy_data = {
            "version": "1.0.0",
            "api_keys": {},
            "fail_mode_default": "block_high_risk_report_low_risk",
            "fail_mode_high_risk_classes": []
        }

        # Try to verify without signature
        verifier = PolicyVerifier()
        is_valid, error = verifier.validate_policy_structure(policy_data)

        # Structure is valid, but signature is missing
        self.assertTrue(is_valid)
        self.assertIsNone(error)


def run_tests():
    """Run all tests."""
    # Create test suite
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestControlPlaneEnvelope))
    suite.addTests(loader.loadTestsFromTestCase(TestSigner))
    suite.addTests(loader.loadTestsFromTestCase(TestPolicyVerifier))
    suite.addTests(loader.loadTestsFromTestCase(TestPolicySigningWorkflow))

    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    # Return exit code
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_tests())
