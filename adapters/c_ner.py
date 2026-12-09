"""Candidate C -- DistilBERT multilingual token classification (NER fine-tune).

Weak supervision: the shared SPANS bank tags VALUE tokens in must_block
train rows only (same convention as A -- must_allow placeholders never
teach VALUE). Sentence decision: block iff the max non-O token probability
over the text reaches layer2.threshold.

The fit stage may use the GPU (it is not the deployment constraint);
inference runs on CPU like every candidate. Model: distilbert-base-
multilingual-cased (Apache-2.0), truncated/padded to 128 word-pieces.
"""

from __future__ import annotations

import random

from . import spans_bank
from .base import BaseAdapter, decide, dir_size_mb, fit_device

LABELS = ["O", "B-VALUE", "I-VALUE"]
IGNORE = -100


def _encode(text, tok, max_len):
    """Tokenize one text and align weak-span BIO labels via offset mapping."""
    enc = tok(text, truncation=True, max_length=max_len, return_offsets_mapping=True)
    offsets = enc.pop("offset_mapping")
    spans = spans_bank.char_spans(text)
    labels = []
    prev_in = False
    for s, e in offsets:
        if e <= s:  # special tokens (CLS/SEP/PAD)
            labels.append(IGNORE)
            prev_in = False
            continue
        inside = any(s < se and e > ss for ss, se in spans)
        if inside:
            labels.append(LABELS.index("I-VALUE" if prev_in else "B-VALUE"))
            prev_in = True
        else:
            labels.append(LABELS.index("O"))
            prev_in = False
    enc["labels"] = labels
    return enc


def _pad(examples, pad_id):
    """Collate tokenized examples into padded tensors."""
    import torch

    maxlen = max(len(x["input_ids"]) for x in examples)
    batch = {}
    for key in ("input_ids", "attention_mask", "labels"):
        pad_value = pad_id if key == "input_ids" else (0 if key == "attention_mask" else IGNORE)
        batch[key] = torch.tensor([x[key] + [pad_value] * (maxlen - len(x[key])) for x in examples])
    return batch


def block_probs(model, tok, texts, batch_size=32, max_len=128, device="cpu"):
    """P(value) per text = max over tokens of max(P(B-VALUE), P(I-VALUE)).

    Shared aggregation semantics: C's predict uses it at eval; F distills
    from exactly these teacher probabilities.
    """
    import torch

    out = []
    with torch.no_grad():
        for s in range(0, len(texts), batch_size):
            chunk = texts[s : s + batch_size]
            enc = tok(
                chunk,
                truncation=True,
                max_length=max_len,
                padding=True,
                return_tensors="pt",
            )
            enc.pop("token_type_ids", None)  # DistilBERT has no token-type ids
            enc = {k: v.to(device) for k, v in enc.items()}
            pm = torch.softmax(model(**enc).logits, dim=-1)
            tokmax = torch.maximum(pm[..., 1], pm[..., 2])
            mask = enc["attention_mask"].bool()
            for i in range(tokmax.shape[0]):
                out.append(float(tokmax[i][mask[i]].max()) if mask[i].any() else 0.0)
    return out


def teacher_probs_from_artifact(model_dir, texts, batch_size=64, max_len=128, device=None):
    """Load a trained C_ner artifact and return its soft block probabilities
    (used by the F_distill student; device defaults to fit_device)."""
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModelForTokenClassification.from_pretrained(model_dir)
    model.to(device or fit_device()).eval()
    return block_probs(model, tok, texts, batch_size, max_len, device or "cpu")


class NerAdapter(BaseAdapter):
    name = "C_ner"

    # -- fit -----------------------------------------------------------------
    def fit(self, train_rows):
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer, set_seed

        set_seed(self.seed)
        random.seed(self.seed)
        rows = self.subsample([r for r in train_rows if r["label"] == "must_block"])
        max_len = self.max_len
        epochs = int(self.cfg.get("fit", {}).get("epochs", 2))
        lr = float(self.l2.get("lr", 2e-5))
        batch = int(self.l2.get("fit_batch_size", 32))
        device = fit_device()

        tok = AutoTokenizer.from_pretrained(self.l2["model_id"])
        examples = [_encode(r["text"], tok, max_len) for r in rows]
        print(
            "[C_ner] %d weak-span must_block examples, device=%s" % (len(examples), device),
            flush=True,
        )

        model = AutoModelForTokenClassification.from_pretrained(
            self.l2["model_id"],
            num_labels=len(LABELS),
            id2label={i: l for i, l in enumerate(LABELS)},
            label2id={l: i for i, l in enumerate(LABELS)},
        )
        model.to(device)
        model.train()

        order = list(range(len(examples)))
        random.Random(self.seed).shuffle(order)
        optim = torch.optim.AdamW(model.parameters(), lr=lr)
        step = 0
        for epoch in range(epochs):
            running = 0.0
            for s in range(0, len(order), batch):
                idxs = order[s : s + batch]
                inputs = _pad([examples[i] for i in idxs], tok.pad_token_id or 0)
                for k in inputs:
                    inputs[k] = inputs[k].to(device)
                loss = model(**inputs).loss
                loss.backward()
                optim.step()
                optim.zero_grad()
                running += float(loss.detach())
                step += 1
                if step % 50 == 0:
                    print(
                        "[C_ner] epoch %d step %d loss %.4f" % (epoch, step, running / 50),
                        flush=True,
                    )
                    running = 0.0

        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(self.artifact_dir)
        tok.save_pretrained(self.artifact_dir)
        return self

    # -- predict -------------------------------------------------------------
    def load(self):
        from transformers import AutoModelForTokenClassification, AutoTokenizer

        self._tok = AutoTokenizer.from_pretrained(self.artifact_dir)
        self._model = AutoModelForTokenClassification.from_pretrained(self.artifact_dir)
        self._model.to("cpu").eval()
        return self

    def predict(self, texts):
        probs = block_probs(
            self._model, self._tok, texts, self.batch_size, self.max_len, device="cpu"
        )
        return [decide(p, self.threshold) for p in probs]

    # -- persistence ---------------------------------------------------------
    def save(self):
        pass  # fit already save_pretrained()s the artifact dir

    def metadata(self):
        return {
            "latency_model": "DistilBERT-multilingual token classifier forward (128 wp)",
            "size_mb": dir_size_mb(self.artifact_dir),
            "deps": ["transformers", "torch"],
            "license": "Apache-2.0 (model card)",
            "quantization": "int8 dynamic (torch/ONNX) available, not measured",
        }
