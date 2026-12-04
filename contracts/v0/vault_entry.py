"""Compatibility shim: VaultEntry model mirroring contracts/v0/vault_entry.schema.json."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class VaultEntryCrypto(BaseModel):
    alg: str = "aes-256-gcm"
    nonce: str
    key_ref: str


class VaultEntry(BaseModel):
    """One placeholder <-> one encrypted value, within one session (ADR-003)."""

    vault_entry_id: str
    schema_version: str = "0.0.1"
    tenant_id: str = "ten_default"
    session_id: str
    placeholder: str = Field(pattern=r"^<[A-Z][A-Z0-9_]{1,30}_[0-9]{1,6}>$")
    data_class: str
    entity_type: Optional[str] = None
    value_hmac: str
    ciphertext: str
    crypto: VaultEntryCrypto
    state: str = "active"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime
    restore_count: int = 0
    last_restored_at: Optional[datetime] = None
    ext: Optional[dict[str, Any]] = None


__all__ = ["VaultEntry", "VaultEntryCrypto"]
