"""Candidate D -- GLiNER zero-shot NER (urchade/gliner_multi-v2.1).

fit() is a true no-op: the entity-type label list is a configuration input
consumed at inference time, which is exactly the entity-drift adaptability
story under test (new taxonomy -> edit configs/compare/D_gliner.yaml, no
training at all). Block iff any entity of any listed type is found at or
above layer2.threshold.
"""

from __future__ import annotations

import json

from .base import ALLOW, BLOCK, BaseAdapter, hf_cache_size_mb


class GlinerAdapter(BaseAdapter):
    name = "D_gliner"

    # -- fit (no training; pin the label list + warm the hub cache) ----------
    def fit(self, train_rows):
        self._labels = list(self.l2["labels"])
        from gliner import GLiNER

        # Eval children run with HF_HUB_OFFLINE=1 -- materialize the snapshot
        # into the local cache now (load only; zero training happens here).
        GLiNER.from_pretrained(self.l2["model_id"])
        return self

    def save(self):
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        (self.artifact_dir / "labels.json").write_text(
            json.dumps(self._labels, ensure_ascii=False, indent=1) + "\n"
        )

    def load(self):
        from gliner import GLiNER

        self._labels = json.loads((self.artifact_dir / "labels.json").read_text())
        self._model = GLiNER.from_pretrained(self.l2["model_id"])
        self._model.eval()
        return self

    # -- predict -------------------------------------------------------------
    def predict(self, texts):
        out = []
        for text in texts:
            ents = self._model.predict_entities(text, self._labels, threshold=self.threshold)
            out.append(BLOCK if ents else ALLOW)
        return out

    def metadata(self):
        return {
            "latency_model": "mDeBERTa-v3-base zero-shot NER forward per text",
            "size_mb": hf_cache_size_mb(self.l2["model_id"]),
            "deps": ["gliner", "transformers", "torch"],
            "license": "MIT (model card)",
            "quantization": "int8 dynamic (torch) available, not measured",
        }
