#!/usr/bin/env python3
"""
Policy Loader - Load per-key policy from config.
"""

import logging
from typing import Dict, List

logger = logging.getLogger(__name__)

class ApiKeyPolicy:
    """Per-API-key policy."""

    def __init__(
        self,
        key: str,
        actions: List[str],
        fail_mode_override: str | None = None,
    ):
        self.key = key
        self.actions = actions
        self.fail_mode_override = fail_mode_override

    def get_action(self, data_class: str) -> str:
        """
        Get action for a data class.

        Args:
            data_class: Data class (e.g., credentials, trade_secrets)

        Returns:
            Action (allow, redact, warn, block)
        """
        # In real implementation, this would check data class specific rules
        return self.actions[0] if self.actions else "allow"

class Policy:
    """Global policy configuration."""

    def __init__(
        self,
        version: str,
        api_keys: Dict[str, ApiKeyPolicy],
        fail_mode_default: str = "block_high_risk_report_low_risk",
        fail_mode_high_risk_classes: List[str] = None,
    ):
        self.version = version
        self.api_keys = api_keys
        self.fail_mode_default = fail_mode_default
        self.fail_mode_high_risk_classes = fail_mode_high_risk_classes or []

    def get_api_key_policy(self, key: str) -> Optional[ApiKeyPolicy]:
        """Get policy for a specific API key."""
        return self.api_keys.get(key)

def load_policy() -> Policy:
    """
    Load policy from environment variables.

    Returns:
        Policy object
    """
    # In real implementation, this would load from YAML/JSON file
    # For now, we use environment variables

    # Map API keys to policies
    api_keys = {
        "key_1": ApiKeyPolicy(
            key="key_1",
            actions=["allow"],
            fail_mode_override=None,
        ),
        "key_2": ApiKeyPolicy(
            key="key_2",
            actions=["warn"],
            fail_mode_override=None,
        ),
    }

    fail_mode_default = "block_high_risk_report_low_risk"
    fail_mode_high_risk_classes = ["credentials", "trade_secrets", "export_controlled"]

    policy = Policy(
        version="1.0.0",
        api_keys=api_keys,
        fail_mode_default=fail_mode_default,
        fail_mode_high_risk_classes=fail_mode_high_risk_classes,
    )

    logger.info(f"Loaded policy: version={policy.version}, default_fail_mode={policy.fail_mode_default}")

    return policy

def reload_policy() -> Policy:
    """Reload policy from configuration."""
    return load_policy()
