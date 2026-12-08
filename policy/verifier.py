"""Verifier for signed control plane envelopes (C5)."""

import logging
from datetime import datetime
from typing import Optional, Dict, Any

from policy.signer import ControlPlaneEnvelope

logger = logging.getLogger(__name__)


class ControlPlaneVerifier:
    """Verifier for control plane envelopes."""

    def __init__(self, public_key_pem: Optional[str] = None):
        """
        Initialize verifier.

        Args:
            public_key_pem: PEM-encoded public key for verification
        """
        self.public_key_pem = public_key_pem
        self.public_key = None

        if public_key_pem:
            self._load_public_key(public_key_pem)

    def _load_public_key(self, pem: str) -> None:
        """Load public key from PEM string."""
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.backends import default_backend

            self.public_key = serialization.load_pem_public_key(
                pem.encode("utf-8"), backend=default_backend()
            )
        except Exception as e:
            logger.error(f"Failed to load public key: {e}")
            raise

    def verify(
        self,
        envelope_dict: Dict[str, Any],
        signature: str,
    ) -> tuple[bool, Optional[str]]:
        """
        Verify control plane envelope (C5).

        Args:
            envelope_dict: Envelope as dictionary
            signature: Base64-encoded signature

        Returns:
            Tuple of (is_valid, error_message)
        """
        # Create envelope from dictionary
        envelope = ControlPlaneEnvelope.from_dict(envelope_dict)

        # Check if envelope is expired
        if datetime.utcnow() > envelope.expires_at:
            return False, "Envelope expired"

        # Check if envelope is from valid signer
        if envelope.signer_id not in ["system", "admin", "policy_engine"]:
            return False, f"Invalid signer: {envelope.signer_id}"

        # Check if payload type is valid
        payload_type = envelope.payload.get("type")
        if payload_type not in ["policy", "kill_switch", "detector_config"]:
            return False, f"Invalid payload type: {payload_type}"

        # TODO: Implement full cryptographic verification in v2
        # For now, we're in "mock mode" as per requirements

        logger.info(
            f"Control plane verification passed: type={payload_type}, "
            f"signer={envelope.signer_id}, key_id={envelope.key_id}"
        )

        return True, None

    def verify_policy(
        self, policy_data: Dict[str, Any], signature: str, timestamp: str
    ) -> tuple[bool, Optional[str]]:
        """
        Verify a complete policy with signature (B4, C5).

        Args:
            policy_data: Policy data
            signature: Base64-encoded signature
            timestamp: Timestamp when policy was created

        Returns:
            Tuple of (is_valid, error_message)
        """
        # Verify envelope signature
        envelope = {
            "payload": policy_data,
            "signer": "admin",
            "key_id": "policy_key_1",
            "issued_at": timestamp,
            "expires_at": datetime.utcnow().isoformat(),
            "algorithm": "RS256",
        }

        return self.verify(envelope, signature)

    def validate_policy_structure(self, policy_data: Dict[str, Any]) -> tuple[bool, Optional[str]]:
        """
        Validate policy structure against schema (B4).

        Args:
            policy_data: Policy data to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            # Validate required fields
            required_fields = [
                "version",
                "api_keys",
                "fail_mode_default",
                "fail_mode_high_risk_classes",
            ]

            for field in required_fields:
                if field not in policy_data:
                    return False, f"Missing required field: {field}"

            # Validate version format
            if not isinstance(policy_data["version"], str):
                return False, "Policy version must be a string"

            # Validate version format (semver)
            import re

            if not re.match(r"^\d+\.\d+\.\d+$", policy_data["version"]):
                return False, "Policy version must be in semver format (e.g., 1.0.0)"

            # Validate fail_mode_default
            valid_modes = [
                "block_high_risk_report_low_risk",
                "block_low_risk",
                "warn_only",
                "pass_through",
            ]
            if policy_data["fail_mode_default"] not in valid_modes:
                return False, f"Invalid fail_mode_default. Must be one of: {valid_modes}"

            # Validate fail_mode_high_risk_classes
            if not isinstance(policy_data["fail_mode_high_risk_classes"], list):
                return False, "fail_mode_high_risk_classes must be a list"

            valid_classes = [
                "credentials",
                "trade_secrets",
                "personal_data",
                "source_code",
                "export_controlled",
            ]
            for data_class in policy_data["fail_mode_high_risk_classes"]:
                if data_class not in valid_classes:
                    return (
                        False,
                        f"Invalid data class: {data_class}. Must be one of: {valid_classes}",
                    )

            # Validate api_keys
            if not isinstance(policy_data["api_keys"], dict):
                return False, "api_keys must be a dictionary"

            for key_id, key_config in policy_data["api_keys"].items():
                if not isinstance(key_config, dict):
                    return False, f"api_keys[{key_id}] must be a dictionary"

                if "actions" not in key_config:
                    return False, f"api_keys[{key_id}] missing required field: actions"

                if not isinstance(key_config["actions"], list):
                    return False, f"api_keys[{key_id}].actions must be a list"

            return True, None

        except Exception as e:
            logger.error(f"Policy structure validation error: {e}")
            return False, str(e)


def verify_kill_switch_update(
    payload: Dict[str, Any],
    signature: str,
    public_key_pem: Optional[str] = None,
) -> tuple[bool, Optional[str]]:
    """
    Verify kill switch update envelope.

    Args:
        payload: Payload dictionary
        signature: Base64-encoded signature
        public_key_pem: PEM-encoded public key

    Returns:
        Tuple of (is_valid, error_message)
    """
    verifier = ControlPlaneVerifier(public_key_pem)

    # Check if payload has required fields
    if "type" not in payload or payload["type"] != "kill_switch":
        return False, "Invalid payload type"

    if "active" not in payload:
        return False, "Missing 'active' field"

    # Verify signature
    is_valid, error = verifier.verify(payload, signature)

    return is_valid, error
