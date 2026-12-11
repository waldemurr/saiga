"""Tests for the T2 TextCNN detector (ADR-009/Task 6)."""

import os
import pytest
import tempfile
from detection.detectors.t2_textcnn import (
    CONFIRM_THRESHOLD,
    TextCNNDetector,
    get_detector,
)


class TestTextCNNDetectorPassthroughMode:
    """Without a TextCNN model on disk, the detector must degrade safely."""

    def test_missing_model_returns_no_findings(self, tmp_path, monkeypatch):
        monkeypatch.setenv("T2_TEXTCNN_MODEL_PATH", str(tmp_path / "nope"))
        c = TextCNNDetector(model_path=str(tmp_path / "nope"))
        assert c.detect("my password is hunter2") == []

    def test_missing_model_classify_returns_empty(self, tmp_path):
        c = TextCNNDetector(model_path=str(tmp_path / "nope"))
        assert c.classify("anything") == []

    def test_singleton_stable(self):
        assert get_detector() is get_detector()

    def test_threshold_sane(self):
        assert 0.0 < CONFIRM_THRESHOLD < 1.0


class FakeTextCNNDetector(TextCNNDetector):
    """Injects fake scores to test the confirm threshold logic."""

    def __init__(self, scores):
        self._fake = scores

    def classify(self, text, max_chars=4000):
        return sorted(self._fake, key=lambda x: x["confidence"], reverse=True)


class TestConfirmThreshold:
    def test_above_threshold_becomes_finding(self):
        c = FakeTextCNNDetector(
            [
                {"data_class": "credentials", "confidence": 0.9},
            ]
        )
        findings = c.detect("text")
        assert len(findings) == 1
        assert findings[0]["data_class"] == "credentials"
        assert findings[0]["detector_id"] == "t2_textcnn"

    def test_below_threshold_ignored(self):
        c = FakeTextCNNDetector(
            [
                {"data_class": "credentials", "confidence": 0.3},
            ]
        )
        assert c.detect("text") == []

    def test_multi_label(self):
        c = FakeTextCNNDetector(
            [
                {"data_class": "personal_data", "confidence": 0.8},
                {"data_class": "trade_secrets", "confidence": 0.6},
                {"data_class": "source_code", "confidence": 0.2},
            ]
        )
        findings = c.detect("text")
        assert {f["data_class"] for f in findings} == {"personal_data", "trade_secrets"}

    def test_sorted_findings(self):
        c = FakeTextCNNDetector(
            [
                {"data_class": "source_code", "confidence": 0.7},
                {"data_class": "credentials", "confidence": 0.9},
            ]
        )
        findings = c.detect("text")
        assert findings[0]["confidence"] >= findings[1]["confidence"]


class TestTextCNNArchitecture:
    """Test the TextCNN model architecture is correct."""

    def test_model_creation_from_config(self):
        config = {
            "vocab_size": 100,
            "dim": 32,
            "channels": 16,
            "kernels": [3, 4],
            "max_seq_len": 10,
        }

        import torch
        from detection.detectors.t2_textcnn import TextCNN

        model = TextCNN(config)
        assert model.vocab_size == 100
        assert model.embedding.embedding_dim == 32
        assert len(model.convs) == 2

        # Test forward pass
        input_ids = torch.randint(0, 100, (2, 10))  # batch=2, seq_len=10
        output = model(input_ids)
        assert output.shape == (2, 5)  # batch_size, num_classes

    def test_forward_pass_with_padding(self):
        """Test that padding (0) is handled correctly."""
        config = {
            "vocab_size": 100,
            "dim": 32,
            "channels": 16,
            "kernels": [3],
            "max_seq_len": 10,
        }

        import torch
        from detection.detectors.t2_textcnn import TextCNN

        model = TextCNN(config)
        model.eval()

        # Input with padding
        input_ids = torch.tensor([[1, 2, 3, 0, 0, 0, 0, 0, 0, 0]])
        output = model(input_ids)
        assert output.shape == (1, 5)


class TestTextCNNIntegration:
    """Integration tests with real model if available."""

    @pytest.mark.skipif(
        not os.path.exists("corpus/models/t2_textcnn"),
        reason="F_distill model not available",
    )
    def test_real_model_loads(self):
        """Test that the real F_distill model can be loaded."""
        c = TextCNNDetector(model_path="corpus/models/t2_textcnn")
        assert c.available
        assert c._model is not None
        assert c._vocab is not None
        assert c._config is not None

    @pytest.mark.skipif(
        not os.path.exists("corpus/models/t2_textcnn"),
        reason="F_distill model not available",
    )
    def test_real_model_detects(self):
        """Test that the real model can detect."""
        c = TextCNNDetector(model_path="corpus/models/t2_textcnn")
        assert c.available

        # Should return findings with confidence >= threshold
        findings = c.detect("This is a test message")
        assert isinstance(findings, list)

        # All findings should have required fields
        for f in findings:
            assert "data_class" in f
            assert "confidence" in f
            assert "detector_id" in f
            assert "reason" in f
            assert f["detector_id"] == "t2_textcnn"
            assert f["confidence"] >= CONFIRM_THRESHOLD
