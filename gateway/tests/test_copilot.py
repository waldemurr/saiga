"""Tests for the Analyst Copilot routes (B5, Slice 6)."""

import pytest

from gateway.routes_copilot import _classify_intent


class TestIntentClassification:
    @pytest.mark.parametrize(
        "question,expected",
        [
            ("What was blocked in the last 24 hours?", "decisions_by_hour"),
            ("Show detections over the last day by hour", "decisions_by_hour"),
            ("Show me the trend over the last week", "decisions_by_day"),
            ("What data classes are detected most?", "findings_by_class"),
            ("Which detector fires most often?", "findings_by_detector"),
            ("What was blocked recently?", "blocked_recent"),
            ("Any audit events of note?", "events_by_type"),
            ("Sessions summary for the last week", "sessions_summary"),
        ],
    )
    def test_known_intents(self, question, expected):
        assert _classify_intent(question) == expected

    def test_fallback_is_decisions_by_day(self):
        assert _classify_intent("zzz gibberish ???") == "decisions_by_day"

    def test_class_intent_has_priority_for_leak(self):
        assert _classify_intent("what data is leaking") == "findings_by_class"


class TestSafeQueries:
    def test_all_queries_are_read_only(self):
        from gateway.routes_copilot import SAFE_QUERIES

        import re

        forbidden = ("insert", "update", "delete", "drop", "alter", "create", "grant")
        for name, sql in SAFE_QUERIES.items():
            low = sql.lower()
            for word in forbidden:
                assert not re.search(rf"\b{word}\b", low), (
                    f"{name} contains forbidden keyword '{word}'"
                )

    def test_no_raw_text_columns(self):
        from gateway.routes_copilot import SAFE_QUERIES

        for name, sql in SAFE_QUERIES.items():
            assert "raw_text" not in sql.lower(), f"{name} exposes raw text (A5)"

    def test_required_query_families_present(self):
        from gateway.routes_copilot import SAFE_QUERIES

        for required in ("findings_by_class", "blocked_recent", "decisions_by_day"):
            assert required in SAFE_QUERIES
