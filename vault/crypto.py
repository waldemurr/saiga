"""Vault encryption utilities using AES-GCM."""

import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend

# Master key from environment (should be set at deployment)
VAULT_MASTER_KEY = os.getenv("VAULT_MASTER_KEY", "default-test-key-32-bytes-long!!")


def encrypt(text: str) -> str:
    """
    Encrypt text using AES-GCM.

    Args:
        text: Plain text to encrypt

    Returns:
        Base64-encoded ciphertext
    """
    # Ensure key is 32 bytes
    key = VAULT_MASTER_KEY.encode("utf-8")[:32]

    # Generate nonce (12 bytes for GCM)
    nonce = os.urandom(12)

    # Create AES-GCM cipher
    aesgcm = AESGCM(key)

    # Encrypt
    ciphertext = aesgcm.encrypt(nonce, text.encode("utf-8"), None)

    # Combine nonce and ciphertext
    combined = nonce + ciphertext

    # Encode as base64
    return base64.b64encode(combined).decode("utf-8")


def decrypt(encrypted_text: str) -> str:
    """
    Decrypt text using AES-GCM.

    Args:
        encrypted_text: Base64-encoded ciphertext

    Returns:
        Decrypted plain text

    Raises:
        ValueError: If decryption fails
    """
    # Decode base64
    combined = base64.b64decode(encrypted_text.encode("utf-8"))

    # Extract nonce (first 12 bytes)
    nonce = combined[:12]

    # Extract ciphertext
    ciphertext = combined[12:]

    # Ensure key is 32 bytes
    key = VAULT_MASTER_KEY.encode("utf-8")[:32]

    # Create AES-GCM cipher
    aesgcm = AESGCM(key)

    # Decrypt
    try:
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Decryption failed: {e}")


def generate_working_token(session_id: str) -> str:
    """
    Generate a working token for session-scoped redaction.

    Format: WORKING_<session_id>_<random_16_bytes>

    Args:
        session_id: Session identifier

    Returns:
        Working token
    """
    random_bytes = os.urandom(16)
    random_hex = random_bytes.hex()
    return f"WORKING_{session_id}_{random_hex}"
