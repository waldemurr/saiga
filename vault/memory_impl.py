#!/usr/bin/env python3
"""
Vault In-Memory Implementation.
Session-scoped, TTL enforcement, policy-defined restore (A3).
"""

import logging
import time
import secrets
import string
from typing import Dict, Optional
from datetime import datetime

from vault.interface import VaultInterface, VaultEntry

logger = logging.getLogger(__name__)


class InMemoryVault(VaultInterface):
    """In-memory vault implementation for v1."""

    def __init__(self, ttl: int = 3600):
        """
        Initialize in-memory vault.

        Args:
            ttl: Time-to-live in seconds (default 1 hour)
        """
        self.ttl = ttl
        self.entries: Dict[str, VaultEntry] = {}
        self.lock = asyncio.Lock() if hasattr(asyncio, "Lock") else None

    async def store(self, entry: VaultEntry) -> None:
        """Store a vault entry."""
        async with self.lock:
            self.entries[entry.working_token] = entry
            logger.debug(
                f"Stored vault entry: session={entry.session_id}, entity={entry.entity_id}, token={entry.working_token[:16]}..."
            )

    async def restore(self, session_id: str, working_token: str) -> Optional[str]:
        """
        Restore original text from working token.

        Restore behavior is policy-driven (warn | block | pass-with-marker per A3).

        Args:
            session_id: Session identifier
            working_token: Working token to restore

        Returns:
            Original text if restore policy allows, None otherwise
        """
        async with self.lock:
            entry = self.entries.get(working_token)

            if not entry:
                logger.warning(f"Working token not found: {working_token[:16]}...")
                return None

            if entry.session_id != session_id:
                logger.warning(
                    f"Session mismatch: session_id={session_id}, entry.session_id={entry.session_id}"
                )
                return None

            if entry.is_expired():
                logger.warning(f"Vault entry expired: {working_token[:16]}...")
                del self.entries[working_token]
                return None

            # Restore policy determines behavior
            if entry.restore_policy == "block":
                logger.warning(f"Restore blocked by policy: {entry.restore_policy}")
                return None
            elif entry.restore_policy == "warn":
                logger.warning(f"Restore warned by policy: {entry.restore_policy}")
                # Allow through but log warning
                return entry.entity_id
            elif entry.restore_policy == "pass_with_marker":
                # Allow through with marker
                return f"{{{{WORKING_{entry.entity_id}}}}}"
            else:
                logger.warning(
                    f"Unknown restore policy: {entry.restore_policy}, defaulting to warn"
                )
                return entry.entity_id

    async def expire(self, session_id: str) -> int:
        """
        Expire all entries for a session.

        Args:
            session_id: Session identifier

        Returns:
            Number of entries expired
        """
        async with self.lock:
            count = 0
            to_delete = []

            for token, entry in self.entries.items():
                if entry.session_id == session_id:
                    to_delete.append(token)
                    count += 1

            for token in to_delete:
                del self.entries[token]

            logger.info(f"Expired {count} vault entries for session {session_id[:16]}...")
            return count

    async def get_entry(self, session_id: str, entity_id: str) -> Optional[VaultEntry]:
        """Get a vault entry by session and entity ID."""
        async with self.lock:
            for entry in self.entries.values():
                if entry.session_id == session_id and entry.entity_id == entity_id:
                    return entry
            return None

    async def health_check(self) -> bool:
        """Check if vault is healthy."""
        return True

    def generate_working_token(self, session_id: str) -> str:
        """
        Generate a high-entropy working token.

        Format: WORKING_<session_id>_<random_16_bytes>

        This format ensures:
        1. High entropy (16 bytes = 128 bits)
        2. Prefix makes it clear it's a vault token
        3. Session ID in prefix enables quick filtering
        4. Random suffix enables membership check without storing full session

        Args:
            session_id: Session identifier

        Returns:
            Working token
        """
        random_bytes = secrets.token_bytes(16)
        random_hex = random_bytes.hex()

        token = f"WORKING_{session_id}_{random_hex}"

        logger.debug(f"Generated working token: {token[:32]}...")

        return token
