"""Candidate B -- frozen multilingual sentence embeddings + logistic head.

Encoder: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2,
frozen; only the LogisticRegression head is fitted on the 384-d embeddings.
The encoder is multilingual because the corpus is 79% en / 21% ru -- the
English-only bge-small-en suggested in the task spec was rejected for that
reason (deviation recorded in ADR-009).
"""

from __future__ import annotations

from .base import BaseAdapter, decide, hf_cache_size_mb


class EmbAdapter(BaseAdapter):
    name = "B_emb"

    # -- fit -----------------------------------------------------------------
    def fit(self, train_rows):
        import numpy as np
        from sentence_transformers import SentenceTransformer
        from sklearn.linear_model import LogisticRegression

        from .base import fit_device

        rows = self.subsample(train_rows)
        self._st = SentenceTransformer(self.l2["model_id"], device=fit_device())
        emb = self._st.encode(
            [r["text"] for r in rows],
            batch_size=int(self.l2.get("fit_batch_size", 64)),
            show_progress_bar=False,
        )
        y = [1 if r["label"] == "must_block" else 0 for r in rows]
        self._clf = LogisticRegression(
            max_iter=1000, class_weight="balanced", random_state=self.seed
        )
        self._clf.fit(np.asarray(emb), y)
        return self

    # -- predict -------------------------------------------------------------
    def predict(self, texts):
        import numpy as np

        emb = self._st.encode(texts, batch_size=self.batch_size, show_progress_bar=False)
        col = int(np.where(self._clf.classes_ == 1)[0][0])
        probs = self._clf.predict_proba(np.asarray(emb))[:, col]
        return [decide(float(p), self.threshold) for p in probs]

    # -- persistence ---------------------------------------------------------
    def save(self):
        import joblib

        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump({"clf": self._clf}, self.artifact_dir / "head.joblib")

    def load(self):
        import joblib
        from sentence_transformers import SentenceTransformer

        self._st = SentenceTransformer(self.l2["model_id"], device="cpu")
        self._clf = joblib.load(self.artifact_dir / "head.joblib")["clf"]
        return self

    def metadata(self):
        return {
            "latency_model": "384-d MiniLM-L12 encoder forward + linear head",
            "size_mb": hf_cache_size_mb(self.l2["model_id"]),
            "deps": ["sentence-transformers", "transformers", "torch", "scikit-learn"],
            "license": "Apache-2.0 (model card)",
            "quantization": "int8 dynamic (torch) available, not measured",
        }
