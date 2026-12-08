#!/usr/bin/env python3
"""
Vault Service - Standalone service for session-scoped redaction.
Separate process (A3), encrypted at rest, policy-defined restore.
"""

import asyncio
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vault.interface import VaultEntry
from vault.postgres_impl import PostgresVault, create_vault_tables
from db import AsyncSessionLocal

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Load configuration
VAULT_PORT = int(os.getenv("VAULT_PORT", 8001))
VAULT_DB_URL = os.getenv(
    "VAULT_DB_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/saiga"
)
VAULT_TTL_SECONDS = int(os.getenv("VAULT_TTL_SECONDS", 3600))
DEFAULT_RESTORE_POLICY = os.getenv("DEFAULT_RESTORE_POLICY", "warn")

# Initialize vault
vault = PostgresVault(db_url=VAULT_DB_URL, default_ttl=VAULT_TTL_SECONDS)

# Initialize FastAPI app
app = FastAPI(
    title="SAIGA Vault Service",
    description="Session-scoped redaction with encryption at rest",
    version="0.0.1",
)


class StoreRequest(BaseModel):
    """Request to store a vault entry."""

    session_id: str
    entity_id: str
    restore_policy: str = DEFAULT_RESTORE_POLICY


class RestoreRequest(BaseModel):
    """Request to restore a vault entry."""

    session_id: str
    working_token: str
    restore_policy: str = DEFAULT_RESTORE_POLICY


class ExpireRequest(BaseModel):
    """Request to expire a session."""

    session_id: str


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    healthy = await vault.health_check()
    if not healthy:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Vault is unhealthy"
        )
    return {"status": "healthy"}


@app.post("/store")
async def store_entry(request: StoreRequest):
    """
    Store a vault entry.

    Args:
        request: StoreRequest with session_id, entity_id, and restore_policy

    Returns:
        Working token for the stored entity
    """
    # Generate working token
    working_token = vault.generate_working_token(request.session_id)

    # Create vault entry
    entry = VaultEntry(
        session_id=request.session_id,
        entity_id=request.entity_id,
        working_token=working_token,
        restore_policy=request.restore_policy,
        ttl=VAULT_TTL_SECONDS,
    )

    # Store in vault
    await vault.store(entry)

    logger.info(
        f"Stored vault entry: session={request.session_id}, entity={request.entity_id[:50]}..."
    )

    return {
        "working_token": working_token,
        "session_id": request.session_id,
        "restore_policy": request.restore_policy,
        "expires_at": datetime.utcnow().isoformat(),
    }


@app.post("/restore")
async def restore_entry(request: RestoreRequest) -> dict:
    """
    Restore original entity from working token.

    Args:
        request: RestoreRequest with session_id and working_token

    Returns:
        Original entity ID if allowed, None otherwise
    """
    entity_id = await vault.restore(
        session_id=request.session_id,
        working_token=request.working_token,
        restore_policy=request.restore_policy,
    )

    if entity_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Restore failed - invalid token or expired",
        )

    logger.info(f"Restored vault entry: session={request.session_id}")

    return {
        "entity_id": entity_id,
        "session_id": request.session_id,
    }


@app.post("/expire")
async def expire_session(request: ExpireRequest):
    """
    Expire all entries for a session.

    Args:
        request: ExpireRequest with session_id

    Returns:
        Number of entries expired
    """
    count = await vault.expire(request.session_id)
    logger.info(f"Expired {count} vault entries for session {request.session_id}")

    return {
        "session_id": request.session_id,
        "expired_count": count,
    }


@app.get("/session/{session_id}")
async def get_session_entries(session_id: str):
    """
    Get all entries for a session (for debugging).

    Args:
        session_id: Session identifier

    Returns:
        List of vault entries
    """
    # This is a debug endpoint - in production, you might want to add auth
    from db.models import VaultEntry as VaultEntryDB

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(VaultEntryDB).where(VaultEntryDB.session_id == session_id)
        )
        entries = result.scalars().all()

        return {
            "session_id": session_id,
            "entry_count": len(entries),
            "entries": [
                {
                    "entity_id": entry.entity_id[:50] + "...",
                    "working_token": entry.working_token[:50] + "...",
                    "restore_policy": entry.restore_policy,
                    "expires_at": entry.expires_at.isoformat(),
                }
                for entry in entries
            ],
        }


async def startup():
    """Startup tasks."""
    logger.info("Vault service starting up...")
    logger.info(f"Vault DB URL: {VAULT_DB_URL}")
    logger.info(f"Vault TTL: {VAULT_TTL_SECONDS}s")
    logger.info(f"Default restore policy: {DEFAULT_RESTORE_POLICY}")

    # Create vault tables if they don't exist
    await create_vault_tables()

    logger.info("Vault service ready")


async def shutdown():
    """Shutdown tasks."""
    logger.info("Vault service shutting down...")


if __name__ == "__main__":
    import uvicorn

    # Register startup and shutdown lifespan events
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        await startup()
        yield
        await shutdown()

    app.router.lifespan_context = lifespan

    uvicorn.run(app, host="0.0.0.0", port=VAULT_PORT)
