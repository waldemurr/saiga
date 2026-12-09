"""Uniform adapter contract for the layer-2 comparison (Task 6, ADR-009).

Every candidate exposes the same three calls regardless of the underlying
technology (rules, embeddings, NER fine-tune, zero-shot NER, industrial
stack, distilled student):

    fit(train_rows) -> self     # learn from train-split rows only; no-op allowed
    predict(texts)  -> ["block" | "allow", ...]   # one decision per text, verbatim
    metadata()      -> latency_model / size_mb / deps / license / quantization

Fairness rules enforced by scripts/compare.py:
  * the holdout text reaches the adapter verbatim (no shared preprocessing);
  * thresholds, seeds and thread counts come from the candidate's pinned
    config and are fixed BEFORE the holdout is ever scored;
  * fitting sees train-split rows only; the holdout is carved from the
    validation split and is never used for tuning;
  * a candidate's fit may consume at most fit.max_train_rows train rows,
    sampled with the harness seed from its eligible set (A/B/F: all rows,
    C: must_block rows -- weak spans only exist there).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

BLOCK = "block"
ALLOW = "allow"


def to_decision(label: str) -> str:
    """Corpus label -> binary decision (the one shared label mapping)."""
    return BLOCK if label == "must_block" else ALLOW


def decide(p_block: float, threshold: float) -> str:
    return BLOCK if p_block >= threshold else ALLOW


def fit_device() -> str:
    """Device for the fit stage ONLY (GPU allowed; eval is always CPU-pinned)."""
    want = os.environ.get("SAIGA_COMPARE_FIT_DEVICE", "auto")
    if want != "auto":
        return want
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def hf_cache_size_mb(model_id: str) -> Optional[float]:
    """On-disk size of a cached HF model snapshot (None if not cached)."""
    try:
        from huggingface_hub import scan_cache_dir

        for repo in scan_cache_dir().repos:
            if repo.repo_id == model_id:
                return round(repo.size_on_disk / 1e6, 1)
    except Exception:
        return None
    return None


def dir_size_mb(path: Path) -> float:
    total = 0
    for p in Path(path).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return round(total / 1e6, 1)


class BaseAdapter:
    """Contract + shared config plumbing. See module docstring."""

    name = "base"
    requires: Optional[str] = None  # another candidate's artifact (fit order)

    def __init__(self, cfg: dict, artifact_dir: Path):
        self.cfg = cfg
        self.artifact_dir = Path(artifact_dir)
        self.l2 = cfg.get("layer2", {}) or {}
        self.threshold = float(self.l2.get("threshold", 0.5))
        self.seed = int(cfg.get("seed", 20261209))
        self.batch_size = int(self.l2.get("batch_size", 32))
        self.max_len = int(self.l2.get("max_seq_len", 128))

    # -- lifecycle ----------------------------------------------------------
    def fit(self, train_rows: Iterable[dict]) -> "BaseAdapter":
        """Learn from train rows ({id,text,label,vertical,pool,...}). No-op allowed."""
        return self

    def predict(self, texts: List[str]) -> List[str]:
        """One 'block' | 'allow' decision per text. Text arrives verbatim."""
        raise NotImplementedError

    def metadata(self) -> Dict[str, Any]:
        """{latency_model, size_mb, deps, license, quantization} for the report."""
        raise NotImplementedError

    def save(self) -> None:
        """Persist fitted state into artifact_dir (default: nothing to persist)."""

    def load(self) -> "BaseAdapter":
        """Load fitted state from artifact_dir (default: nothing to load)."""
        return self

    def warmup(self) -> None:
        """One throwaway predict so cold-start ends after first-touch costs."""
        self.predict(["warmup@example.com password=hunter2"])

    def subsample(self, rows: list) -> list:
        """Cap the fit budget at fit.max_train_rows rows, harness-seeded."""
        import random

        limit = int(self.cfg.get("fit", {}).get("max_train_rows", 15000))
        rows = list(rows)
        if len(rows) <= limit:
            return rows
        return random.Random(self.seed).sample(rows, limit)
