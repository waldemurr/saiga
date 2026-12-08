"""Tests for the Judge prompt engineering and verdict parsing (E5)."""

import pytest

from judge.prompt_engineer import PromptEngineer


@pytest.fixture
def pe():
    return PromptEngineer()


class TestBuildMessages:
    def test_system_prompt_and_fewshot_present(self, pe):
        messages = pe.build_messages(text="hello world")
        assert messages[0]["role"] == "system"
        assert "JSON" in messages[0]["content"]
        roles = [m["role"] for m in messages]
        assert "assistant" in roles  # few-shot examples

    def test_text_included(self, pe):
        messages = pe.build_messages(text="my password is hunter2")
        last = messages[-1]["content"]
        assert "my password is hunter2" in last

    def test_context_included(self, pe):
        ctx = [{"role": "user", "content": "earlier message"}]
        messages = pe.build_messages(text="body", context=ctx)
        assert "earlier message" in messages[-1]["content"]

    def test_long_text_truncated(self, pe):
        messages = pe.build_messages(text="x" * 10000)
        assert "[truncated]" in messages[-1]["content"]

    def test_candidate_class_hint(self, pe):
        messages = pe.build_messages(text="body", candidate_class="credentials")
        assert "credentials" in messages[-1]["content"]


class TestParseVerdict:
    def test_clean_json(self, pe):
        raw = '{"is_sensitive": true, "data_class": "credentials", "confidence": 0.9, "reasoning": "api key"}'
        v = pe.parse_verdict(raw)
        assert v["is_sensitive"] is True
        assert v["data_class"] == "credentials"
        assert v["confidence"] == 0.9

    def test_markdown_fenced_json(self, pe):
        raw = '```json\n{"is_sensitive": false, "data_class": "benign", "confidence": 0.8, "reasoning": "ok"}\n```'
        v = pe.parse_verdict(raw)
        assert v["is_sensitive"] is False
        assert v["data_class"] == "benign"

    def test_json_with_surrounding_prose(self, pe):
        raw = 'Sure! Here is my verdict: {"is_sensitive": true, "data_class": "personal_data", "confidence": 0.7, "reasoning": "passport"} hope that helps'
        v = pe.parse_verdict(raw)
        assert v["data_class"] == "personal_data"

    def test_parse_failure_defaults_safe(self, pe):
        v = pe.parse_verdict("I cannot answer that question in JSON.")
        assert v["is_sensitive"] is False
        assert v["data_class"] == "benign"
        assert v["reasoning"] == "judge_parse_failed"

    def test_empty_input(self, pe):
        assert pe.parse_verdict("")["reasoning"] == "judge_parse_failed"

    def test_invalid_class_sanitized(self, pe):
        raw = '{"is_sensitive": true, "data_class": "SECRET_STUFF", "confidence": 0.9, "reasoning": "x"}'
        v = pe.parse_verdict(raw)
        assert v["data_class"] in {
            "credentials",
            "personal_data",
            "trade_secrets",
            "export_controlled",
            "source_code",
            "benign",
        }

    def test_confidence_clamped(self, pe):
        raw = '{"is_sensitive": true, "data_class": "credentials", "confidence": 5.0, "reasoning": "x"}'
        v = pe.parse_verdict(raw)
        assert 0.0 <= v["confidence"] <= 1.0

    def test_non_bool_is_sensitive(self, pe):
        raw = '{"is_sensitive": "yes", "data_class": "credentials", "confidence": 0.9, "reasoning": "x"}'
        v = pe.parse_verdict(raw)
        assert v["is_sensitive"] is True  # truthy string -> bool True
