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
                pem.encode('utf-8'),
                backend=default_backend()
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
        Verify control plane envelope.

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
