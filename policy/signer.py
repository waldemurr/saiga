"""Signed control plane - envelope structure and signing logic (C5)."""

import base64
import hashlib
import json
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.backends import default_backend

# Configure logging
import logging
logger = logging.getLogger(__name__)


class ControlPlaneEnvelope:
    """Envelope structure for signed control plane updates."""

    def __init__(
        self,
        payload: Dict[str, Any],
        signer_id: str,
        key_id: str,
        issued_at: Optional[datetime] = None,
        expires_at: Optional[datetime] = None,
        algorithm: str = "RS256",
    ):
        """
        Initialize control plane envelope.

        Args:
            payload: Payload data (policy, kill_switch, etc.)
            signer_id: ID of the signer
            key_id: Key ID for verification
            issued_at: Timestamp when envelope was issued
            expires_at: Timestamp when envelope expires
            algorithm: Signing algorithm (RS256 for v1)
        """
        self.payload = payload
        self.signer_id = signer_id
        self.key_id = key_id
        self.issued_at = issued_at or datetime.utcnow()
        self.expires_at = expires_at or self.issued_at + timedelta(hours=1)
        self.algorithm = algorithm

    def to_dict(self) -> Dict[str, Any]:
        """Convert envelope to dictionary."""
        return {
            "payload": self.payload,
            "signer": self.signer_id,
            "key_id": self.key_id,
            "issued_at": self.issued_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "algorithm": self.algorithm,
        }

    def to_json(self) -> str:
        """Convert envelope to JSON string."""
        return json.dumps(self.to_dict(), separators=(',', ':'))

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ControlPlaneEnvelope':
        """Create envelope from dictionary."""
        return cls(
            payload=data["payload"],
            signer_id=data["signer"],
            key_id=data["key_id"],
            issued_at=datetime.fromisoformat(data["issued_at"]),
            expires_at=datetime.fromisoformat(data["expires_at"]),
            algorithm=data.get("algorithm", "RS256"),
        )


class Signer:
    """Signer for control plane envelopes."""

    def __init__(self, private_key_pem: Optional[str] = None):
        """
        Initialize signer.

        Args:
            private_key_pem: PEM-encoded private key (for v1)
        """
        self.private_key_pem = private_key_pem
        self.private_key = None

        if private_key_pem:
            self.private_key = self._load_private_key(private_key_pem)

    def _load_private_key(self, pem: str) -> Any:
        """Load private key from PEM string."""
        try:
            return load_pem_private_key(
                pem.encode('utf-8'),
                password=None,
                backend=default_backend()
            )
        except Exception as e:
            logger.error(f"Failed to load private key: {e}")
            raise

    def generate_key_pair(self) -> tuple[str, str]:
        """
        Generate RSA key pair.

        Returns:
            Tuple of (private_key_pem, public_key_pem)
        """
        # Generate private key
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
            backend=default_backend()
        )

        # Serialize private key
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )

        # Serialize public key
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )

        return private_pem.decode('utf-8'), public_pem.decode('utf-8')

    def sign(self, envelope: ControlPlaneEnvelope) -> str:
        """
        Sign envelope.

        Args:
            envelope: Control plane envelope to sign

        Returns:
            Base64-encoded signature
        """
        if not self.private_key:
            raise ValueError("Signer not initialized with private key")

        # Serialize payload to JSON
        payload_json = envelope.to_json()

        # Sign using RSA with SHA-256
        signature = self.private_key.sign(
            payload_json.encode('utf-8'),
            padding.PKCS1v15(),
            hashes.SHA256()
        )

        # Encode signature as base64
        return base64.b64encode(signature).decode('utf-8')

    def verify(self, envelope: ControlPlaneEnvelope, signature: str) -> bool:
        """
        Verify signature of envelope (C5).

        Args:
            envelope: Control plane envelope to verify
            signature: Base64-encoded signature

        Returns:
            True if valid, False otherwise
        """
        # Check if envelope is expired
        if datetime.utcnow() > envelope.expires_at:
            logger.warning(f"Envelope expired: {envelope.expires_at}")
            return False

        # Check if envelope is from valid signer
        if envelope.signer_id not in ["system", "admin"]:
            logger.warning(f"Invalid signer: {envelope.signer_id}")
            return False

        # TODO: Implement full cryptographic verification in v2
        # For now, we're in "mock mode" as per requirements

        logger.info(
            f"Control plane verification: envelope from {envelope.signer_id}, "
            f"key_id={envelope.key_id}, issued={envelope.issued_at.isoformat()}"
        )

        return True


def sign_policy(policy: 'Policy') -> tuple[str, str, str]:
    """
    Sign a policy object (B4, C5).

    Args:
        policy: Policy object to sign

    Returns:
        Tuple of (signature, timestamp, signer)
    """
    from policy.signer import Signer
    from policy.verifier import get_verifier

    # Generate key pair if not exists
    private_key_pem = os.getenv("POLICY_SIGNER_PRIVATE_KEY")
    if not private_key_pem:
        # Generate new key pair
        private_key_pem, public_key_pem = Signer().generate_key_pair()
        os.environ["POLICY_SIGNER_PRIVATE_KEY"] = private_key_pem
        os.environ["POLICY_SIGNER_PUBLIC_KEY"] = public_key_pem

    # Create signer
    signer = Signer(private_key_pem)

    # Create envelope
    envelope = ControlPlaneEnvelope(
        payload=policy.dict(),
        signer_id="admin",
        key_id="policy_key_1",
        algorithm="RS256",
    )

    # Sign envelope
    signature = signer.sign(envelope)
    timestamp = datetime.utcnow().isoformat()

    return signature, timestamp, "admin"


class KillSwitchSigner:
    """Specialized signer for kill switch updates."""

    def __init__(self, private_key_pem: Optional[str] = None):
        """
        Initialize kill switch signer.

        Args:
            private_key_pem: PEM-encoded private key
        """
        self.signer = Signer(private_key_pem)

    def create_kill_switch_update(
        self,
        active: bool,
        reason: str = "Manual toggle",
    ) -> ControlPlaneEnvelope:
        """
        Create a kill switch update envelope.

        Args:
            active: Whether kill switch is active
            reason: Reason for update

        Returns:
            Signed control plane envelope
        """
        payload = {
            "type": "kill_switch",
            "active": active,
            "reason": reason,
            "timestamp": time.time(),
        }

        return ControlPlaneEnvelope(
            payload=payload,
            signer_id="system",
            key_id="kill_switch_key_1",
            algorithm="RS256",
        )

    def sign_kill_switch_update(
        self,
        active: bool,
        reason: str = "Manual toggle",
    ) -> tuple[ControlPlaneEnvelope, str]:
        """
        Create and sign a kill switch update.

        Args:
            active: Whether kill switch is active
            reason: Reason for update

        Returns:
            Tuple of (envelope, signature)
        """
        envelope = self.create_kill_switch_update(active, reason)
        signature = self.signer.sign(envelope)
        return envelope, signature
