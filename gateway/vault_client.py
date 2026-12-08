#!/usr/bin/env python3
"""
Vault Client - Client for gateway to communicate with vault.
"""

import logging
import uuid
from typing import Optional
from datetime import datetime

from vault.interface import VaultInterface, VaultEntry
from contracts.v0.vault_entry import VaultEntry as VaultEntrySchema

logger = logging.getLogger(__name__)


class VaultClient:
    """Client for vault operations."""

    def __init__(self, ttl: int = 3600):
        """
        Initialize vault client.

        Args:
            ttl: Time-to-live in seconds
        """
        self.ttl = ttl
        self.vault: VaultInterface = None

    async def initialize(self, vault_impl: VaultInterface):
        """Initialize vault client with implementation."""
        self.vault = vault_impl

    async def create_session(self, session_id: Optional[str] = None) -> str:
        """
        Create a new session.

        Args:
            session_id: Optional session ID (generates if not provided)

        Returns:
            Session ID
        """
        if session_id is None:
            session_id = f"ses_{uuid.uuid4().hex[:26]}"

        logger.debug(f"Created session: {session_id[:16]}...")

        return session_id

    async def store_entity(
        self,
        session_id: str,
        entity_id: str,
        restore_policy: str = "warn",
    ) -> str:
        """
        Store an entity in the vault.

        Args:
            session_id: Session identifier
            entity_id: Entity ID (e.g., PERSON_7)
            restore_policy: Restore behavior (warn | block | pass_with_marker)

        Returns:
            Working token for later restoration
        """
        if not self.vault:
            raise RuntimeError("Vault not initialized")

        # Generate working token
        working_token = self.vault.generate_working_token(session_id)

        # Create vault entry
        entry = VaultEntry(
            session_id=session_id,
            entity_id=entity_id,
            working_token=working_token,
            restore_policy=restore_policy,
            ttl=self.ttl,
        )

        # Store in vault
        await self.vault.store(entry)

        logger.debug(
            f"Stored entity in vault: session={session_id[:16]}..., entity={entity_id}, token={working_token[:32]}..."
        )

        return working_token

    async def restore_entity(
        self,
        session_id: str,
        working_token: str,
    ) -> Optional[str]:
        """
        Restore entity from working token.

        Args:
            session_id: Session identifier
            working_token: Working token

        Returns:
            Original entity ID or None if not allowed
        """
        if not self.vault:
            raise RuntimeError("Vault not initialized")

        entity_id = await self.vault.restore(session_id, working_token)

        if entity_id:
            logger.debug(f"Restored entity: {entity_id}")

        return entity_id

    async def expire_session(self, session_id: str) -> int:
        """
        Expire all entries for a session.

        Args:
            session_id: Session identifier

        Returns:
            Number of entries expired
        """
        if not self.vault:
            raise RuntimeError("Vault not initialized")

        return await self.vault.expire(session_id)

    async def get_session_entries(self, session_id: str) -> list[str]:
        """
        Get all working tokens for a session.

        Args:
            session_id: Session identifier

        Returns:
            List of working tokens
        """
        if not self.vault:
            raise RuntimeError("Vault not initialized")

        # This is a simple implementation; in production you'd store a mapping
        tokens = []
        for entry in self.vault.entries.values():
            if entry.session_id == session_id:
                tokens.append(entry.working_token)

        return tokens

    async def health_check(self) -> bool:
        """Check if vault is healthy."""
        if not self.vault:
            return False
        return await self.vault.health_check()
