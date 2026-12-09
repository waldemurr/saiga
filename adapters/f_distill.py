"""Candidate F -- distilled TextCNN student (~3.0M parameters).

Teacher: the trained C_ner artifact. Distillation targets: the teacher's
soft block probability per train text (identical aggregation semantics to
C's predict, via c_ner.block_probs) mixed with the hard corpus label;
loss = BCE(student, hard) + soft_weight * MSE(student, teacher).

Student: Embedding(vocab<=30k x 96) + Conv1d kernels 3/4/5 (128 channels
each, max-over-time pooling) + linear head -- about 3.0M parameters, pure
torch, the CPU-friendly deployable variant of C.

Module-level imports stay stdlib-only (torch inside functions, the student
architecture lives in _textcnn) so an eval child only ever loads its own
stack (peak-RSS isolation).
"""

from __future__ import annotations

import json
import random
from collections import Counter

from . import spans_bank
from .base import BaseAdapter, decide, dir_size_mb, fit_device
from .c_ner import teacher_probs_from_artifact


class DistillAdapter(BaseAdapter):
    name = "F_distill"
    requires = "C_ner"

    # -- fit -----------------------------------------------------------------
    def fit(self, train_rows):
        import torch
        import torch.nn as nn

        from ._textcnn import TextCNN

        teacher_dir = self.artifact_dir.parent / self.l2.get("teacher", "C_ner")
        if not teacher_dir.exists():
            raise SystemExit(
                "F_distill needs the trained teacher artifact at %s "
                "(fit C_ner first)" % teacher_dir
            )
        rows = self.subsample(train_rows)
        texts = [r["text"] for r in rows]
        epochs = int(self.cfg.get("fit", {}).get("epochs", 3))
        batch = int(self.l2.get("fit_batch_size", 128))
        lr = float(self.l2.get("lr", 1e-3))
        soft_w = float(self.l2.get("soft_weight", 0.5))
        device = fit_device()

        torch.manual_seed(self.seed)
        random.seed(self.seed)
        vocab = self._build_vocab(texts)
        self._vocab = vocab

        print(
            "[F_distill] teacher soft labels for %d rows (device=%s)..." % (len(texts), device),
            flush=True,
        )
        soft = teacher_probs_from_artifact(
            teacher_dir, texts, batch_size=64, max_len=self.max_len, device=device
        )
        y = torch.tensor([1.0 if r["label"] == "must_block" else 0.0 for r in rows])
        soft = torch.tensor(soft)

        model = TextCNN(
            len(vocab) + 2,
            dim=int(self.l2.get("embed_dim", 96)),
            channels=int(self.l2.get("channels", 128)),
            kernels=tuple(self.l2.get("kernels", [3, 4, 5])),
        )
        model.to(device).train()
        optim = torch.optim.AdamW(model.parameters(), lr=lr)
        order = list(range(len(texts)))
        random.Random(self.seed).shuffle(order)
        bce = nn.BCEWithLogitsLoss()
        mse = nn.MSELoss()
        step = 0
        for epoch in range(epochs):
            running = 0.0
            for s in range(0, len(order), batch):
                idx = order[s : s + batch]
                ids = self._encode_ids([texts[i] for i in idx]).to(device)
                target = y[idx].to(device)
                teach = soft[idx].to(device)
                logits = model(ids)
                loss = bce(logits, target) + soft_w * mse(torch.sigmoid(logits), teach)
                loss.backward()
                optim.step()
                optim.zero_grad()
                running += float(loss.detach())
                step += 1
                if step % 20 == 0:
                    print(
                        "[F_distill] epoch %d step %d loss %.4f" % (epoch, step, running / 20),
                        flush=True,
                    )
                    running = 0.0
        print(
            "[F_distill] params: %.2fM" % (sum(p.numel() for p in model.parameters()) / 1e6),
            flush=True,
        )

        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        torch.save(model.state_dict(), self.artifact_dir / "textcnn.pt")
        (self.artifact_dir / "vocab.json").write_text(json.dumps(vocab, ensure_ascii=False) + "\n")
        (self.artifact_dir / "student_config.json").write_text(
            json.dumps(
                {
                    "vocab_size": len(vocab) + 2,
                    "dim": int(self.l2.get("embed_dim", 96)),
                    "channels": int(self.l2.get("channels", 128)),
                    "kernels": list(self.l2.get("kernels", [3, 4, 5])),
                    "max_seq_len": self.max_len,
                    "teacher": self.l2.get("teacher", "C_ner"),
                },
                indent=1,
            )
            + "\n"
        )
        return self

    # -- vocab / encoding ----------------------------------------------------
    def _build_vocab(self, texts):
        counts = Counter()
        for t in texts:
            counts.update(spans_bank.word_tokenize(t))
        max_vocab = int(self.l2.get("max_vocab", 30000))
        items = [(w, c) for w, c in counts.most_common() if c >= 2][:max_vocab]
        return {w: i + 2 for i, (w, _) in enumerate(items)}  # 0=pad, 1=unk

    def _encode_ids(self, texts):
        import torch

        pad, unk = 0, 1
        seqs = []
        for t in texts:
            ids = [self._vocab.get(w, unk) for w in spans_bank.word_tokenize(t)[: self.max_len]]
            seqs.append(ids or [unk])
        maxlen = max(len(s) for s in seqs)
        return torch.tensor([s + [pad] * (maxlen - len(s)) for s in seqs])

    # -- predict -------------------------------------------------------------
    def load(self):
        import torch

        from ._textcnn import TextCNN

        conf = json.loads((self.artifact_dir / "student_config.json").read_text())
        self._vocab = json.loads((self.artifact_dir / "vocab.json").read_text())
        self._model = TextCNN(
            conf["vocab_size"],
            dim=conf["dim"],
            channels=conf["channels"],
            kernels=tuple(conf["kernels"]),
        )
        self._model.load_state_dict(
            torch.load(self.artifact_dir / "textcnn.pt", map_location="cpu")
        )
        self._model.to("cpu").eval()
        self.max_len = int(conf.get("max_seq_len", self.max_len))
        return self

    def predict(self, texts):
        import torch

        probs = []
        with torch.no_grad():
            for s in range(0, len(texts), self.batch_size):
                ids = self._encode_ids(texts[s : s + self.batch_size])
                probs.extend(torch.sigmoid(self._model(ids)).tolist())
        return [decide(p, self.threshold) for p in probs]

    def metadata(self):
        return {
            "latency_model": "TextCNN forward (torch, 128 tokens; 1.57M fitted params)",
            "size_mb": dir_size_mb(self.artifact_dir),
            "deps": ["torch"],
            "license": "n/a (trained in repo); teacher Apache-2.0",
            "quantization": "int8 dynamic (torch) available, not measured",
        }
