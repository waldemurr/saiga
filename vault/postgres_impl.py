"""Vault implementation using PostgreSQL with encryption at rest."""

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select, update, func, Column
from sqlalchemy.ext.asyncio import AsyncSession

from vault.interface import VaultEntry, VaultInterface
from vault.crypto import encrypt, decrypt, generate_working_token

# Configure logging
logger = logging.getLogger(__name__)


class PostgresVault(VaultInterface):
    """PostgreSQL-based vault implementation with encryption at rest."""

    def __init__(self, db_url: str, default_ttl: int = 3600):
        """
        Initialize PostgreSQL vault.

        Args:
            db_url: PostgreSQL connection URL
            default_ttl: Default TTL for vault entries in seconds
        """
        self.db_url = db_url
        self.default_ttl = default_ttl

    async def store(self, entry: VaultEntry) -> None:
        """
        Store a vault entry encrypted at rest.

        Args:
            entry: Vault entry to store
        """
        # Encrypt the entity before storing
        encrypted_entity = encrypt(entry.entity_id)

        # Store in PostgreSQL
        from db.models import VaultEntry as DBVaultEntry

        db_entry = DBVaultEntry(
            session_id=entry.session_id,
            entity_id=encrypted_entity,
            working_token=entry.working_token,
            restore_policy=entry.restore_policy,
            ttl=entry.ttl,
            created_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(seconds=entry.ttl),
        )

        async with self._get_session() as session:
            session.add(db_entry)
            await session.commit()

        logger.debug(f"Stored vault entry for session {entry.session_id}, entity {entry.entity_id}")

    async def restore(
        self,
        session_id: str,
        working_token: str,
        restore_policy: str = "warn"
    ) -> Optional[str]:
        """
        Restore original entity from working token.

        Args:
            session_id: Session identifier
            working_token: Working token provided by user
            restore_policy: Restore policy (warn | block | pass-with-marker)

        Returns:
            Original entity ID if restore policy allows, None otherwise
        """
        # Verify working token format and membership
        if not working_token.startswith(f"WORKING_{session_id}_"):
            logger.warning(f"Invalid working token format for session {session_id}")
            return None

        # Extract session_id from token
        try:
            token_session_id = working_token.split("_")[1]
        except (IndexError, ValueError):
            logger.warning(f"Malformed working token: {working_token}")
            return None

        # Verify session_id matches
        if token_session_id != session_id:
            logger.warning(f"Session ID mismatch in working token")
            return None

        # Retrieve vault entry
        async with self._get_session() as session:
            result = await session.execute(
                select(db.models.VaultEntry).where(
                    db.models.VaultEntry.session_id == session_id
                )
            )
            db_entry = result.scalar_one_or_none()

            if not db_entry:
                logger.warning(f"Vault entry not found for session {session_id}")
                return None

            # Check if expired
            if datetime.utcnow() > db_entry.expires_at:
                logger.warning(f"Vault entry expired for session {session_id}")
                await self.expire(session_id)
                return None

            # Decrypt entity
            try:
                entity_id = decrypt(db_entry.entity_id)
            except Exception as e:
                logger.error(f"Failed to decrypt vault entry: {e}")
                return None

            # Apply restore policy
            if restore_policy == "block":
                logger.info(f"Restore policy 'block' for session {session_id}")
                return None
            elif restore_policy == "pass-with-marker":
                # Return marker instead of actual entity
                logger.info(f"Restore policy 'pass-with-marker' for session {session_id}")
                return f"{{{{WORKING_{session_id}_marker}}}}"
            else:  # warn
                logger.info(f"Restore policy 'warn' for session {session_id}")
                return entity_id

        return None

    async def expire(self, session_id: str) -> int:
        """
        Expire all entries for a session.

        Args:
            session_id: Session identifier

        Returns:
            Number of entries expired
        """
        from db.models import VaultEntry as DBVaultEntry

        async with self._get_session() as session:
            result = await session.execute(
                select(DBVaultEntry).where(DBVaultEntry.session_id == session_id)
            )
            entries = result.scalars().all()

            for entry in entries:
                await session.delete(entry)

            await session.commit()

            logger.info(f"Expired {len(entries)} vault entries for session {session_id}")
            return len(entries)

    async def get_entry(
        self,
        session_id: str,
        entity_id: str
    ) -> Optional[VaultEntry]:
        """
        Get a vault entry by session and entity ID.

        Args:
            session_id: Session identifier
            entity_id: Entity identifier

        Returns:
            VaultEntry if found, None otherwise
        """
        from db.models import VaultEntry as DBVaultEntry

        async with self._get_session() as session:
            result = await session.execute(
                select(DBVaultEntry).where(
                    DBVaultEntry.session_id == session_id,
                    DBVaultEntry.entity_id == entity_id
                )
            )
            db_entry = result.scalar_one_or_none()

            if not db_entry:
                return None

            return VaultEntry(
                session_id=db_entry.session_id,
                entity_id=entity_id,
                working_token=db_entry.working_token,
                restore_policy=db_entry.restore_policy,
                ttl=db_entry.ttl,
            )

    async def health_check(self) -> bool:
        """
        Check if vault is healthy.

        Returns:
            True if healthy, False otherwise
        """
        try:
            async with self._get_session() as session:
                result = await session.execute(select(1))
                await session.commit()
            return True
        except Exception as e:
            logger.error(f"Vault health check failed: {e}")
            return False

    async def _get_session(self) -> AsyncSession:
        """Get a database session."""
        from db import AsyncSessionLocal

        return AsyncSessionLocal()


async def create_vault_tables():
    """Create vault tables (for initialization)."""
    from db import engine, Base
    from db.models import VaultEntry as VaultEntryDB

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


class VaultEntryDB(Base):
    """Database model for vault entries."""
    __tablename__ = 'vault_entries'

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), nullable=False, index=True)
    entity_id = Column(String(512), nullable=False)  # Encrypted
    working_token = Column(String(128), nullable=False, unique=True, index=True)
    restore_policy = Column(String(32), nullable=False, default='warn')
    ttl = Column(Integer, nullable=False, default=3600)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
