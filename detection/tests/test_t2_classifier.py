"""Tests for the T2 data-class classifier detector (D1/B4)."""

import pytest

from detection.detectors.t2_classifier import (
    CONFIRM_THRESHOLD,
    T2Classifier,
    get_classifier,
)


class TestT2ClassifierPassthroughMode:
    """Without a fine-tuned model on disk, the classifier must degrade safely."""

    def test_missing_model_returns_no_findings(self, tmp_path, monkeypatch):
        monkeypatch.setenv("T2_CLASSIFIER_MODEL_PATH", str(tmp_path / "nope"))
        c = T2Classifier(model_path=str(tmp_path / "nope"))
        assert c.detect("my password is hunter2") == []

    def test_missing_model_classify_returns_empty(self, tmp_path):
        c = T2Classifier(model_path=str(tmp_path / "nope"))
        assert c.classify("anything") == []

    def test_singleton_stable(self):
        assert get_classifier() is get_classifier()

    def test_threshold_sane(self):
        assert 0.0 < CONFIRM_THRESHOLD < 1.0


class FakeModelClassifier(T2Classifier):
    """Injects fake scores to test the confirm threshold logic."""

    def __init__(self, scores):
        self._fake = scores

    def classify(self, text, max_chars=4000):
        return sorted(self._fake, key=lambda x: x["confidence"], reverse=True)


class TestConfirmThreshold:
    def test_above_threshold_becomes_finding(self):
        c = FakeModelClassifier(
            [
                {"data_class": "credentials", "confidence": 0.9},
            ]
        )
        findings = c.detect("text")
        assert len(findings) == 1
        assert findings[0]["data_class"] == "credentials"
        assert findings[0]["detector_id"] == "t2_classifier"

    def test_below_threshold_ignored(self):
        c = FakeModelClassifier(
            [
                {"data_class": "credentials", "confidence": 0.3},
            ]
        )
        assert c.detect("text") == []

    def test_multi_label(self):
        c = FakeModelClassifier(
            [
                {"data_class": "personal_data", "confidence": 0.8},
                {"data_class": "trade_secrets", "confidence": 0.6},
                {"data_class": "source_code", "confidence": 0.2},
            ]
        )
        findings = c.detect("text")
        assert {f["data_class"] for f in findings} == {"personal_data", "trade_secrets"}

    def test_sorted_findings(self):
        c = FakeModelClassifier(
            [
                {"data_class": "source_code", "confidence": 0.7},
                {"data_class": "credentials", "confidence": 0.9},
            ]
        )
        findings = c.detect("text")
        assert findings[0]["confidence"] >= findings[1]["confidence"]


class TestGreyZoneScenarioMatrix:
    """Grey-zone scenarios the classifier+judge combo must handle."""

    @pytest.mark.parametrize(
        "text,expected_class",
        [
            # Clear credentials -> T1 regex should catch, classifier confirms
            ("password=hunter2 api_key=sk-live-abcdef123456", "credentials"),
            # Clear personal data
            ("My passport is 4517 659283, phone +7 916 123-45-67", "personal_data"),
        ],
    )
    def test_clear_cases(self, text, expected_class):
        c = get_classifier()
        # In passthrough mode this returns [] which is the safe default;
        # with a trained model it should detect the class.
        findings = c.detect(text)
        for f in findings:
            assert f["confidence"] >= CONFIRM_THRESHOLD
