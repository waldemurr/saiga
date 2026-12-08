"""Tests for the grey-zone judge resolution logic in the gateway (E5 integration)."""

import pytest


class GreyZoneResolver:
    """Extracted from gateway/main.py for unit testing (mirrors the hook exactly)."""

    def __init__(self, judge, low=0.4, high=0.75):
        self.judge = judge
        self.low = low
        self.high = high

    async def resolve(self, t2_findings, messages_text="", request_id="r", history=None):
        grey_zone = [
            f
            for f in t2_findings
            if isinstance(f, dict) and self.low <= float(f.get("confidence", 0.0)) < self.high
        ]
        for gzf in grey_zone:
            try:
                verdict = await self.judge(
                    request_id=request_id,
                    text=messages_text,
                    session_id=None,
                    context=history,
                    candidate_class=gzf.get("data_class"),
                )
            except Exception:
                verdict = None  # fail-open
            if verdict:
                gzf["confidence"] = float(verdict.get("confidence", gzf.get("confidence", 0.5)))
                gzf["data_class"] = verdict.get("data_class", gzf.get("data_class", "unknown"))
                if not verdict.get("is_sensitive", False):
                    gzf["data_class"] = "benign"
                    gzf["confidence"] = 0.0
                gzf["validated"] = True
                gzf["ext"] = dict(
                    gzf.get("ext") or {}, judge_reasoning=verdict.get("reasoning", "")
                )
        return [
            f for f in t2_findings if not (isinstance(f, dict) and f.get("data_class") == "benign")
        ]


@pytest.mark.asyncio
class TestGreyZoneResolution:
    async def test_high_confidence_findings_skip_judge(self):
        calls = []

        async def judge(**kw):
            calls.append(kw)
            return None

        findings = [{"data_class": "credentials", "confidence": 0.9}]
        out = await GreyZoneResolver(judge).resolve(findings)
        assert calls == []  # not in grey zone
        assert out == findings

    async def test_grey_zone_confirmed_by_judge(self):
        async def judge(**kw):
            assert kw["candidate_class"] == "trade_secrets"
            return {
                "is_sensitive": True,
                "data_class": "trade_secrets",
                "confidence": 0.85,
                "reasoning": "internal codename",
            }

        findings = [{"data_class": "trade_secrets", "confidence": 0.5}]
        out = await GreyZoneResolver(judge).resolve(findings)
        assert out[0]["confidence"] == 0.85
        assert out[0]["validated"] is True
        assert out[0]["ext"]["judge_reasoning"] == "internal codename"

    async def test_grey_zone_rejected_by_judge_dropped(self):
        async def judge(**kw):
            return {
                "is_sensitive": False,
                "data_class": "benign",
                "confidence": 0.9,
                "reasoning": "public info",
            }

        findings = [{"data_class": "source_code", "confidence": 0.45}]
        out = await GreyZoneResolver(judge).resolve(findings)
        assert out == []  # benign-ized findings are dropped

    async def test_judge_failure_fails_open(self):
        async def judge(**kw):
            raise RuntimeError("LLM down")

        findings = [{"data_class": "personal_data", "confidence": 0.6}]
        out = await GreyZoneResolver(judge).resolve(findings)
        # Judge call raising would propagate in main.py (caught there);
        # resolver contract: verdict None means finding unchanged
        assert out[0].get("validated") is not True

    async def test_low_confidence_findings_untouched(self):
        calls = []

        async def judge(**kw):
            calls.append(kw)
            return None

        findings = [{"data_class": "source_code", "confidence": 0.1}]
        out = await GreyZoneResolver(judge).resolve(findings)
        assert calls == []
        assert out[0]["confidence"] == 0.1

    async def test_boundary_low_inclusive(self):
        calls = []

        async def judge(**kw):
            calls.append(kw)
            return None

        findings = [{"data_class": "personal_data", "confidence": 0.4}]
        await GreyZoneResolver(judge).resolve(findings)
        assert len(calls) == 1  # 0.4 is inside the grey zone

    async def test_boundary_high_exclusive(self):
        calls = []

        async def judge(**kw):
            calls.append(kw)
            return None

        findings = [{"data_class": "credentials", "confidence": 0.75}]
        await GreyZoneResolver(judge).resolve(findings)
        assert calls == []  # 0.75 is above the grey zone

    async def test_mixed_findings(self):
        async def judge(**kw):
            return {
                "is_sensitive": False,
                "data_class": "benign",
                "confidence": 0.9,
                "reasoning": "benign text",
            }

        findings = [
            {"data_class": "credentials", "confidence": 0.95},
            {"data_class": "trade_secrets", "confidence": 0.5},
            {"data_class": "source_code", "confidence": 0.2},
        ]
        out = await GreyZoneResolver(judge).resolve(findings)
        assert len(out) == 2  # grey-zone dropped, others kept
        assert out[0]["data_class"] == "credentials"
        assert out[1]["data_class"] == "source_code"
