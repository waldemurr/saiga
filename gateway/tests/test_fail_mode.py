#!/usr/bin/env python3
"""Unit tests for fail-mode selection."""

import asyncio
from policy.loader import Policy, ApiKeyPolicy
from contracts.types import Finding


async def test_fail_mode_high_risk():
    """Test fail-mode selection for high-risk classes."""
    print("Testing fail-mode for high-risk classes...")

    policy = Policy(
        version="1.0.0",
        api_keys={
            "key_1": ApiKeyPolicy(key="key_1", actions=["allow"]),
        },
        fail_mode_default="block_high_risk_report_low_risk",
        fail_mode_high_risk_classes=["credentials", "trade_secrets", "export_controlled"],
    )

    # High-risk class
    findings = [
        Finding(
            finding_id="fnd_test_1",
            schema_version="0.0.1",
            tenant_id="ten_default",
            request_id="req_test_1",
            direction="request",
            data_class="credentials",
            taxonomy_version="1",
            tier="T1",
            confidence=0.95,
            validated=True,
            detector_id="t1",
            detector_version="1.0.0",
            evidence_ref="test_ref",
            created_at="2026-11-26T00:00:00Z",
        )
    ]

    action, fail_mode = await policy.get_action_with_fail_mode(findings)

    assert action == "block", f"Expected action 'block', got '{action}'"
    assert fail_mode == "block_high_risk_report_low_risk", (
        f"Expected fail-mode 'block_high_risk_report_low_risk', got '{fail_mode}'"
    )
    print("✅ Fail-mode for high-risk classes passed")


async def test_fail_mode_low_risk():
    """Test fail-mode selection for low-risk classes."""
    print("Testing fail-mode for low-risk classes...")

    policy = Policy(
        version="1.0.0",
        api_keys={
            "key_1": ApiKeyPolicy(key="key_1", actions=["allow"]),
        },
        fail_mode_default="block_high_risk_report_low_risk",
        fail_mode_high_risk_classes=["credentials", "trade_secrets", "export_controlled"],
    )

    # Low-risk class
    findings = [
        Finding(
            finding_id="fnd_test_2",
            schema_version="0.0.1",
            tenant_id="ten_default",
            request_id="req_test_2",
            direction="request",
            data_class="personal_data",
            taxonomy_version="1",
            tier="T1",
            confidence=0.9,
            validated=True,
            detector_id="t1",
            detector_version="1.0.0",
            evidence_ref="test_ref",
            created_at="2026-11-26T00:00:00Z",
        )
    ]

    action, fail_mode = await policy.get_action_with_fail_mode(findings)

    assert action == "warn", f"Expected action 'warn', got '{action}'"
    assert fail_mode == "block_high_risk_report_low_risk", (
        f"Expected fail-mode 'block_high_risk_report_low_risk', got '{fail_mode}'"
    )
    print("✅ Fail-mode for low-risk classes passed")


async def test_no_findings():
    """Test fail-mode selection when no findings."""
    print("Testing fail-mode with no findings...")

    policy = Policy(
        version="1.0.0",
        api_keys={
            "key_1": ApiKeyPolicy(key="key_1", actions=["allow"]),
        },
        fail_mode_default="block_high_risk_report_low_risk",
        fail_mode_high_risk_classes=["credentials", "trade_secrets", "export_controlled"],
    )

    findings = []

    action, fail_mode = await policy.get_action_with_fail_mode(findings)

    assert action == "allow", f"Expected action 'allow', got '{action}'"
    assert fail_mode == "block_high_risk_report_low_risk", (
        f"Expected fail-mode 'block_high_risk_report_low_risk', got '{fail_mode}'"
    )
    print("✅ Fail-mode with no findings passed")


async def main():
    """Run all tests."""
    print("Running fail-mode unit tests...\n")

    await test_fail_mode_high_risk()
    await test_fail_mode_low_risk()
    await test_no_findings()

    print("\n✅ All fail-mode tests passed!")


if __name__ == "__main__":
    asyncio.run(main())
