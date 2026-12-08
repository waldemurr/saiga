#!/usr/bin/env python3
"""Unit tests for vault."""

import asyncio
import time
from vault.memory_impl import InMemoryVault
from vault.interface import VaultEntry


async def test_store_and_restore():
    """Test storing and restoring vault entries."""
    print("Testing store and restore...")

    vault = InMemoryVault(ttl=3600)

    # Create session
    session_id = "ses_test_123"

    # Store entity
    entity_id = "PERSON_7"
    working_token = vault.generate_working_token(session_id)

    entry = VaultEntry(
        session_id=session_id,
        entity_id=entity_id,
        working_token=working_token,
        restore_policy="warn",
        ttl=3600,
    )

    await vault.store(entry)

    # Restore
    restored = await vault.restore(session_id, working_token)

    assert restored == entity_id, f"Expected {entity_id}, got {restored}"
    print("✅ Store and restore passed")


async def test_restore_policy_block():
    """Test restore policy = block."""
    print("Testing restore policy block...")

    vault = InMemoryVault(ttl=3600)
    session_id = "ses_test_456"
    entity_id = "SECRET_123"

    working_token = vault.generate_working_token(session_id)

    entry = VaultEntry(
        session_id=session_id,
        entity_id=entity_id,
        working_token=working_token,
        restore_policy="block",
        ttl=3600,
    )

    await vault.store(entry)

    # Try to restore with block policy
    restored = await vault.restore(session_id, working_token)

    assert restored is None, "Expected None for block policy"
    print("✅ Restore policy block passed")


async def test_expire_session():
    """Test expiring session."""
    print("Testing expire session...")

    vault = InMemoryVault(ttl=1)  # 1 second TTL

    session_id = "ses_test_789"

    working_token = vault.generate_working_token(session_id)

    entry = VaultEntry(
        session_id=session_id,
        entity_id="PERSON_9",
        working_token=working_token,
        restore_policy="warn",
        ttl=1,
    )

    await vault.store(entry)

    # Should work immediately
    restored = await vault.restore(session_id, working_token)
    assert restored is not None, "Should be able to restore before expiry"

    # Wait for expiry
    await asyncio.sleep(2)

    # Should fail after expiry
    restored = await vault.restore(session_id, working_token)
    assert restored is None, "Should not restore after expiry"

    print("✅ Expire session passed")


async def test_health_check():
    """Test health check."""
    print("Testing health check...")

    vault = InMemoryVault(ttl=3600)
    healthy = await vault.health_check()

    assert healthy is True, "Vault should be healthy"
    print("✅ Health check passed")


async def main():
    """Run all tests."""
    print("Running vault unit tests...\n")

    await test_store_and_restore()
    await test_restore_policy_block()
    await test_expire_session()
    await test_health_check()

    print("\n✅ All vault tests passed!")


if __name__ == "__main__":
    asyncio.run(main())
