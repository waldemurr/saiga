#!/usr/bin/env python3
"""
Policy Loader - Load per-key policy from config.
"""

import logging
import os

logger = logging.getLogger(__name__)


class ApiKeyPolicy:
    """Per-API-key policy."""

    def __init__(
        self,
        key: str,
        actions: list[str],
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
        api_keys: dict[str, ApiKeyPolicy],
        fail_mode_default: str = "block_high_risk_report_low_risk",
        fail_mode_high_risk_classes: list[str] | None = None,
        kill_switch_active: bool = False,
    ):
        self.version = version
        self.api_keys = api_keys
        self.fail_mode_default = fail_mode_default
        self.fail_mode_high_risk_classes = fail_mode_high_risk_classes or []
        self.kill_switch_active = kill_switch_active

    def get_api_key_policy(self, key: str) -> ApiKeyPolicy | None:
        """Get policy for a specific API key."""
        return self.api_keys.get(key)

    def check_kill_switch(self) -> bool:
        """
        Check if kill switch is active.

        Returns:
            True if kill switch is active
        """
        return self.kill_switch_active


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
    kill_switch_active = os.getenv("KILL_SWITCH_ACTIVE", "false").lower() == "true"

    policy = Policy(
        version="1.0.0",
        api_keys=api_keys,
        fail_mode_default=fail_mode_default,
        fail_mode_high_risk_classes=fail_mode_high_risk_classes,
        kill_switch_active=kill_switch_active,
    )

    logger.info(
        f"Loaded policy: version={policy.version}, default_fail_mode={policy.fail_mode_default}, kill_switch_active={policy.kill_switch_active}"
    )

    return policy


def reload_policy() -> Policy:
    """Reload policy from configuration."""
    return load_policy()
