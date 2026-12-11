"""
T2 TextCNN Detector - F_distill TextCNN student (ADR-009/Task 6).

Fast, lightweight text classifier trained on corpus v1.0.2 (35,872 rows, F1 0.925,
0.3ms p95, 6.3MB). Uses pure PyTorch, no transformers dependency. Selected backend
via T2_BACKEND=textcnn|distilbert|off env var.

The model is lazy-loaded (C2 budget) and degrades to "no findings" on any failure,
in line with fail-mode A4.
"""

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

import torch
import torch.nn as nn

logger = logging.getLogger(__name__)

TEXTCNN_VERSION = "textcnn-1.0.0"

# SAIGA taxonomy -> TextCNN labels (from student_config.json)
DATA_CLASSES = [
    "credentials",
    "personal_data",
    "trade_secrets",
    "export_controlled",
    "source_code",
]

# Confidence at or above this is considered confirmed by TextCNN
CONFIRM_THRESHOLD = float(os.getenv("T2_TEXTCNN_THRESHOLD", "0.60"))


class TextCNN(nn.Module):
    """TextCNN model for text classification."""

    def __init__(self, config: Dict[str, Any]):
        """
        Initialize TextCNN model.

        Args:
            config: Model configuration from student_config.json
        """
        super().__init__()
        vocab_size = config.get("vocab_size", 14791)
        dim = config.get("dim", 96)
        channels = config.get("channels", 128)
        kernels = config.get("kernels", [3, 4, 5])
        max_seq_len = config.get("max_seq_len", 128)

        self.vocab_size = vocab_size
        self.embedding = nn.Embedding(vocab_size, dim, padding_idx=0)
        self.convs = nn.ModuleList()
        for kernel_size in kernels:
            self.convs.append(
                nn.Conv1d(dim, channels, kernel_size=kernel_size, padding=kernel_size - 1)
            )
        self.pool = nn.AdaptiveMaxPool1d(1)
        self.fc = nn.Linear(channels * len(kernels), len(DATA_CLASSES))
        self.dropout = nn.Dropout(0.5)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Forward pass.

        Args:
            x: Input tensor of shape (batch_size, max_seq_len)

        Returns:
            Logits of shape (batch_size, num_classes)
        """
        embedded = self.dropout(self.embedding(x))  # (batch, seq_len, dim)
        embedded = embedded.transpose(1, 2)  # (batch, dim, seq_len)

        conv_outs = []
        for conv in self.convs:
            conv_out = conv(embedded)  # (batch, channels, seq_len)
            pooled = self.pool(conv_out).squeeze(-1)  # (batch, channels)
            conv_outs.append(pooled)

        combined = torch.cat(conv_outs, dim=1)  # (batch, channels * num_kernels)
        output = self.fc(combined)
        return output


class TextCNNDetector:
    """TextCNN detector for data class classification."""

    def __init__(self, model_path: Optional[str] = None):
        """
        Initialize TextCNN detector.

        Args:
            model_path: Path to model directory (textcnn.pt, vocab.json, student_config.json)
        """
        self.model_path = model_path or os.getenv(
            "T2_TEXTCNN_MODEL_PATH", "corpus/models/t2_textcnn"
        )
        self._model: Optional[TextCNN] = None
        self._vocab: Optional[Dict[str, int]] = None
        self._config: Optional[Dict[str, Any]] = None
        self._load_time: Optional[float] = None
        self._load_failed = False

    @property
    def available(self) -> bool:
        """Check if model is loaded."""
        return self._model is not None

    def _try_load(self) -> bool:
        """
        Load model once; a missing model keeps the detector in passthrough mode.

        Returns:
            True if model loaded successfully, False otherwise
        """
        if self._model is not None or self._load_failed:
            return self._model is not None

        try:
            # Check if model directory exists
            if not os.path.isdir(self.model_path):
                logger.warning(
                    f"T2 TextCNN model not found at {self.model_path}; "
                    "TextCNN detector runs in passthrough mode (no findings)."
                )
                self._load_failed = True
                return False

            # Load configuration
            config_path = os.path.join(self.model_path, "student_config.json")
            with open(config_path, "r") as f:
                self._config = json.load(f)

            # Load vocabulary
            vocab_path = os.path.join(self.model_path, "vocab.json")
            with open(vocab_path, "r") as f:
                self._vocab = json.load(f)

            # Load model weights
            model_path = os.path.join(self.model_path, "textcnn.pt")
            self._model = TextCNN(self._config)
            state_dict = torch.load(model_path, map_location="cpu")
            self._model.load_state_dict(state_dict)
            self._model.eval()

            self._load_time = time.time()
            logger.info(
                f"T2 TextCNN loaded in {self._load_time:.1f}s "
                f"from {self.model_path} "
                f"(vocab_size={self._config.get('vocab_size')}, "
                f"dim={self._config.get('dim')}, "
                f"kernels={self._config.get('kernels')})"
            )
            return True
        except Exception as e:
            logger.error(f"T2 TextCNN load failed (passthrough mode): {e}")
            self._load_failed = True
            return False

    def _tokenize(self, text: str, max_seq_len: int = 128) -> torch.Tensor:
        """
        Tokenize text using vocabulary.

        Args:
            text: Input text
            max_seq_len: Maximum sequence length

        Returns:
            Token IDs tensor of shape (max_seq_len,)
        """
        tokens = text.lower().split()[:max_seq_len]
        ids = [self._vocab.get(token, 1) for token in tokens]  # 1 = UNK token
        ids = ids + [0] * (max_seq_len - len(ids))  # Pad with 0
        return torch.tensor(ids, dtype=torch.long)

    def classify(self, text: str, max_chars: int = 4000) -> List[Dict[str, Any]]:
        """
        Classify text; returns raw scores per class.

        Args:
            text: Input text
            max_chars: Maximum characters to process

        Returns:
            List of {data_class, confidence} sorted by confidence desc
        """
        if not self._try_load():
            return []

        excerpt = text[:max_chars]
        try:
            # Tokenize
            input_ids = self._tokenize(excerpt, max_seq_len=self._config.get("max_seq_len", 128))

            # Forward pass
            with torch.no_grad():
                logits = self._model(input_ids.unsqueeze(0))  # (1, num_classes)
                probs = torch.softmax(logits, dim=1)[0].tolist()

            # Map to data classes
            scores = [
                {"data_class": DATA_CLASSES[i], "confidence": float(probs[i])}
                for i in range(len(DATA_CLASSES))
            ]
            scores.sort(key=lambda x: x["confidence"], reverse=True)
            return scores
        except Exception as e:
            logger.error(f"T2 TextCNN classification error: {e}")
            return []

    def detect(self, text: str) -> List[Dict[str, Any]]:
        """
        Detect findings: classes at or above CONFIRM_THRESHOLD.

        Findings are detector-local dicts; the server normalizes them
        into contract Findings with tier=T2.

        Args:
            text: Input text

        Returns:
            List of finding dicts with detector_id, data_class, confidence, reason
        """
        scores = self.classify(text)
        return [
            {
                "data_class": s["data_class"],
                "confidence": s["confidence"],
                "detector_id": "t2_textcnn",
                "reason": f"TextCNN classifier score {s['confidence']:.2f} >= {CONFIRM_THRESHOLD}",
            }
            for s in scores
            if s["confidence"] >= CONFIRM_THRESHOLD
        ]


_textcnn_detector: Optional[TextCNNDetector] = None


def get_detector() -> TextCNNDetector:
    """Singleton accessor."""
    global _textcnn_detector
    if _textcnn_detector is None:
        _textcnn_detector = TextCNNDetector()
    return _textcnn_detector
