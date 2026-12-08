#!/usr/bin/env python3
"""
Vault Interface - Abstract interface for vault operations.
In-memory implementation is provided in memory_impl.py.
"""

from abc import ABC, abstractmethod
from typing import Optional
from datetime import datetime, timedelta


class VaultEntry:
    """Vault entry for session-scoped redaction."""

    def __init__(
        self,
        session_id: str,
        entity_id: str,
        working_token: str,
        restore_policy: str,
        ttl: int,
    ):
        self.session_id = session_id
        self.entity_id = entity_id
        self.working_token = working_token
        self.restore_policy = restore_policy
        self.ttl = ttl
        self.created_at = datetime.utcnow()
        self.expires_at = datetime.utcnow() + timedelta(seconds=ttl)

    def is_expired(self) -> bool:
        """Check if entry has expired."""
        return datetime.utcnow() > self.expires_at


class VaultInterface(ABC):
    """Abstract vault interface."""

    @abstractmethod
    async def store(self, entry: VaultEntry) -> None:
        """Store a vault entry."""
        pass

    @abstractmethod
    async def restore(self, session_id: str, working_token: str) -> Optional[str]:
        """
        Restore original text from working token.

        Returns:
            Original text if restore policy allows, None otherwise
        """
        pass

    @abstractmethod
    async def expire(self, session_id: str) -> int:
        """
        Expire all entries for a session.

        Returns:
            Number of entries expired
        """
        pass

    @abstractmethod
    async def get_entry(self, session_id: str, entity_id: str) -> Optional[VaultEntry]:
        """Get a vault entry by session and entity ID."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if vault is healthy."""
        pass
