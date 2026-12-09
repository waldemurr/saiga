"""Candidate A -- JEV: the existing rule/statistical layer-2 baseline.

"JEV" is not a repo symbol; it maps to the weak-tag rules + TF-IDF/logistic
pipeline the detection layer uses today (NerWeakTagRunner, now preserved in
scripts/compare_l3.py). Ported 1:1 -- same SPANS bank, same token features,
same 3:1 negative subsample -- with two harness-pinned deviations recorded
in ADR-009: the subsample seed is the harness seed (20261209, was
20261207) and the row classifiers fit on the same 15k-row subsample as the
tagger (the legacy code fit them on the full train split).

Block rule (unchanged): block only when the row TF-IDF classifier says
must_block AND the token tagger sees a value probability above tau
(strict >; tau = layer2.threshold).
"""

from __future__ import annotations

import random

from . import spans_bank
from .base import BaseAdapter, ALLOW, BLOCK, dir_size_mb


class JevAdapter(BaseAdapter):
    name = "A_jev"

    # -- fit -----------------------------------------------------------------
    def fit(self, train_rows):
        from sklearn.feature_extraction import DictVectorizer
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression

        rows = self.subsample(train_rows)  # tagger AND row classifiers (ADR-009)

        samples, tags = [], []
        for rec in rows:
            if rec["label"] != "must_block":
                continue  # placeholder values in must_allow must not teach VALUE
            toks = spans_bank.tokens(rec["text"])
            labs = spans_bank.token_labels(rec["text"])
            for (tok, _), tag in zip(toks, labs):
                samples.append(self._feats(tok))
                tags.append(tag)
        positives = [i for i, t in enumerate(tags) if t]
        negatives = [i for i, t in enumerate(tags) if not t]
        keep_neg = random.Random(self.seed).sample(
            negatives, min(3 * len(positives), len(negatives))
        )
        idx = sorted(positives + keep_neg)
        self._dv = DictVectorizer(sparse=True)
        X = self._dv.fit_transform([samples[i] for i in idx])
        self._tagger = LogisticRegression(
            max_iter=200, class_weight="balanced", random_state=self.seed
        )
        self._tagger.fit(X, [tags[i] for i in idx])

        self._row_vec = TfidfVectorizer(
            ngram_range=(1, 2), min_df=2, max_features=50000, sublinear_tf=True
        )
        Xr = self._row_vec.fit_transform([r["text"] for r in rows])
        self._label_clf = LogisticRegression(max_iter=300, random_state=self.seed)
        self._label_clf.fit(Xr, [r["label"] for r in rows])
        return self

    # -- predict -------------------------------------------------------------
    @staticmethod
    def _feats(tok: str) -> dict:
        low = tok.lower()
        shape = "".join("d" if c.isdigit() else "x" if c.isalpha() else c for c in tok[:12])
        return {
            "w=" + low: 1,
            "shape=" + shape: 1,
            "len=%d" % min(len(tok), 20): 1,
            ("has_digit" if any(c.isdigit() for c in tok) else "no_digit"): 1,
            ("has_at" if "@" in tok else "no_at"): 1,
            ("has_sep" if any(c in tok for c in ":-_=.") else "no_sep"): 1,
            "prefix=" + low[:3]: 1,
        }

    def predict(self, texts):
        out = []
        for text in texts:
            q = self._row_vec.transform([text])
            row_pred = self._label_clf.predict(q)[0]
            value = False
            toks = [t for t, _ in spans_bank.tokens(text)]
            if toks:
                X = self._dv.transform([self._feats(t) for t in toks])
                probs = self._tagger.predict_proba(X)[:, 1]
                value = bool((probs > self.threshold).any())
            out.append(BLOCK if (row_pred == "must_block" and value) else ALLOW)
        return out

    # -- persistence ---------------------------------------------------------
    def save(self):
        import joblib

        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "dv": self._dv,
                "tagger": self._tagger,
                "row_vec": self._row_vec,
                "label_clf": self._label_clf,
            },
            self.artifact_dir / "model.joblib",
        )

    def load(self):
        import joblib

        d = joblib.load(self.artifact_dir / "model.joblib")
        self._dv = d["dv"]
        self._tagger = d["tagger"]
        self._row_vec = d["row_vec"]
        self._label_clf = d["label_clf"]
        return self

    def metadata(self):
        return {
            "latency_model": "TF-IDF transform + linear row clf + token tagger (sklearn)",
            "size_mb": dir_size_mb(self.artifact_dir),
            "deps": ["scikit-learn"],
            "license": "n/a (repo code; sklearn BSD-3)",
            "quantization": "n/a (linear models)",
        }
