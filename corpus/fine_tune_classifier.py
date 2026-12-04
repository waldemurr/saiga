#!/usr/bin/env python3
"""
Fine-tune DistilBERT multi-label classifier for SAIGA data classes (B4).

Trains on the labeled corpus (corpus/v0/*.jsonl) with format:
    {"text": "...", "labels": ["credentials", "personal_data"]}
Unlabeled examples use {"text": "...", "labels": []}.

Usage:
    uv run python corpus/fine_tune_classifier.py --corpus corpus/v0 --out corpus/models/t2_classifier --epochs 3
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

LABELS = [
    "credentials",
    "personal_data",
    "trade_secrets",
    "export_controlled",
    "source_code",
]


def load_corpus(corpus_dir: str) -> list[dict]:
    """Load all .jsonl files from corpus dir."""
    samples = []
    corpus_path = Path(corpus_dir)
    files = sorted(corpus_path.glob("*.jsonl")) or sorted(corpus_path.glob("*.json"))
    for f in files:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    if "text" in rec:
                        samples.append(rec)
                except json.JSONDecodeError:
                    continue
    return samples


def build_dataset(samples: list[dict], tokenizer, label2id: dict):
    from datasets import Dataset

    def encode(batch):
        multi_hot = [0.0] * len(LABELS)
        for lbl in batch.get("labels", []):
            if lbl in label2id:
                multi_hot[label2id[lbl]] = 1.0
        tokenized = tokenizer(
            batch["text"], truncation=True, max_length=512, padding="max_length"
        )
        tokenized["labels"] = [multi_hot]
        return tokenized

    ds = Dataset.from_list(samples)
    ds = ds.map(encode, remove_columns=ds.column_names)
    return ds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default="corpus/v0", help="Corpus dir with .jsonl")
    parser.add_argument("--out", default="corpus/models/t2_classifier", help="Output model dir")
    parser.add_argument("--base-model", default="distilbert-base-multilingual-cased")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    args = parser.parse_args()

    try:
        import torch
        from transformers import (
            AutoModelForSequenceClassification,
            AutoTokenizer,
            Trainer,
            TrainingArguments,
        )
    except ImportError:
        logger.error(
            "torch/transformers/datasets are required: pip install torch transformers datasets"
        )
        sys.exit(1)

    samples = load_corpus(args.corpus)
    if not samples:
        logger.error(f"No samples found in {args.corpus}")
        sys.exit(1)

    logger.info(f"Loaded {len(samples)} samples from {args.corpus}")

    label2id = {l: i for i, l in enumerate(LABELS)}
    id2label = {i: l for i, l in enumerate(LABELS)}

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.base_model,
        num_labels=len(LABELS),
        problem_type="multi_label_classification",
        id2label=id2label,
        label2id=label2id,
    )

    ds = build_dataset(samples, tokenizer, label2id)
    split = ds.train_test_split(test_size=0.1, seed=42) if len(samples) >= 20 else {"train": ds}

    training_args = TrainingArguments(
        output_dir=args.out,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        learning_rate=args.lr,
        logging_steps=10,
        save_strategy="no",
        report_to=[],
    )

    trainer = Trainer(model=model, args=training_args, train_dataset=split["train"])
    trainer.train()

    os.makedirs(args.out, exist_ok=True)
    trainer.save_model(args.out)
    tokenizer.save_pretrained(args.out)
    logger.info(f"Model saved to {args.out}")

    # Report in-sample accuracy proxy (subset)
    if "test" in split and len(split["test"]) > 0:
        logger.info("Running held-out evaluation...")
        preds = trainer.predict(split["test"])
        import numpy as np

        probs = 1 / (1 + np.exp(-preds.predictions))
        gold = np.array(split["test"]["labels"])
        pred_bin = (probs >= 0.5).astype(int)
        exact = (pred_bin == gold).all(axis=1).mean()
        logger.info(f"Held-out exact-match accuracy: {exact:.3f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
