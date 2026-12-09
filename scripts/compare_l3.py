#!/usr/bin/env python3
"""Fair-comparison harness for SAIGA layer-3 approaches.

Runs two experiment configs on the SAME deterministic holdout and emits one
table. The configs must differ in exactly one top-level field (the swapped
layer, normally `layer3`); anything else is rejected, so a comparison is
honest by construction.

    python scripts/compare.py \
        --a configs/compare/A-rag-tfidf-k8.yaml \
        --b configs/compare/B-ner-weaktag.yaml [--limit 300]

Approaches (configs/compare/*.yaml):
  rag_vote      TF-IDF retrieval over the train split, neighbour vote
                (no LLM; the retrieval-only form of layer-3 RAG)
  rag_llm       retrieval + LLM judge over the retrieved exemplars (opt-in:
                needs SAIGA_LLM_BASE_URL, see layer3.llm in the config)
  agent_rag     agent-side retrieval: the LLM drafts an answer, is shown k
                retrieved neighbours, and answers again -- two calls/item
  ner_weaktag   supervised stand-in for a NER fine-tune: weak regex-span
                token tagger gating a supervised row classifier. Swap in a
                transformer NER by adding a new approach here.

Holdout: carved from the validation split with the config seed, stratified
by vertical x label, and NEVER used for fitting. Retrieval indexes and any
fitting see train rows only.

Metrics: accuracy, macro-F1, retrieval hit-rate (top-k contains a gold-label
neighbour; retrieval approaches only), latency, token cost -- per vertical
and combined, with paired-bootstrap 95% CIs on the accuracy/F1 delta.

Reports: reports/compare-<ts>.json + a markdown table.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from validate import load_hf, load_local, load_snapshot  # noqa: E402

DEFAULT_OUT = REPO / "reports"
LABELS = ("must_block", "must_allow")
CLASSES = ("personal_data", "credentials", "source_code", "trade_secrets", "export_controlled")
BOOTSTRAP_ITERS = 1000


def log(msg: str) -> None:
    print("[compare] %s" % msg, flush=True)


# ----------------------------------------------------------- config checks


def load_config(path: str) -> dict:
    import yaml

    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for key in ("dataset", "seed", "holdout", "layer3"):
        if key not in cfg:
            raise SystemExit("%s: missing required key %r" % (path, key))
    return cfg


def swapped_field(a: dict, b: dict) -> str:
    """The single top-level field in which the configs differ, else fail.

    `name` is exempt: it labels the report rows, it is not a condition.
    """
    keys = set(a) | set(b) - {"name"}
    diff = sorted(k for k in keys if k != "name" and a.get(k) != b.get(k))
    if len(diff) != 1:
        raise SystemExit(
            "configs must differ in EXACTLY one top-level field (besides the "
            "report label `name`); differing: %s\n"
            "(fix the configs so only the swapped layer differs)"
            % (", ".join(diff) if diff else "nothing -- configs are identical")
        )
    return diff[0]


def load_rows(cfg: dict, data_override: str | None, source: str | None) -> list:
    """Data source: --source wins ('auto' = out/hf-<pinned revision>, 'hf' =
    the Hub, or a snapshot/frozen-build dir); then --data; then the config's
    dataset block."""
    if source and source != "config":
        if source == "auto" or source == "hf":
            from validate import resolve_source

            return resolve_source(source)
        return load_snapshot(Path(source))
    ds = cfg["dataset"]
    if data_override or ds.get("source", "local") == "local":
        path = Path(data_override or ds.get("local_path") or "corpus/v1/all")
        if not path.is_absolute():
            path = REPO / path
        return load_local(path)
    return load_hf(ds["repo"], ds.get("revision", "main"))


def carve_holdout(rows: list, cfg: dict, limit: int | None) -> list:
    val = [r for r in rows if r["split"] == "validation"]
    rng = random.Random(int(cfg["seed"]))
    total = int(len(val) * float(cfg["holdout"].get("fraction", 0.3)))
    if limit:
        total = min(limit, total)
    strata: dict = {}
    for rec in val:
        strata.setdefault((rec["vertical"], rec["label"]), []).append(rec)
    holdout = []
    for key in sorted(strata):
        group = sorted(strata[key], key=lambda r: r["id"])
        rng.shuffle(group)
        holdout.extend(group[: round(total * len(group) / len(val))])
    return holdout


# ---------------------------------------------------------------- runners


class RagVoteRunner:
    """Retrieval-only layer-3: k nearest train neighbours vote."""

    approach = "rag_vote"
    needs_llm = False

    def __init__(self, cfg: dict):
        self.k = int(cfg.get("retrieval", {}).get("k", 8))
        self.scope = cfg.get("retrieval", {}).get("scope", "vertical")
        self.ngram = tuple(cfg.get("retrieval", {}).get("ngram", [1, 2]))

    def fit(self, train_rows: list) -> None:
        from sklearn.feature_extraction.text import TfidfVectorizer

        self.indexes = {}
        groups: dict = {}
        for rec in train_rows:
            groups.setdefault(rec["vertical"] if self.scope == "vertical" else "all", []).append(
                rec
            )
        for key, rows in groups.items():
            vec = TfidfVectorizer(
                ngram_range=self.ngram, min_df=2, max_features=50000, sublinear_tf=True
            )
            self.indexes[key] = {
                "vec": vec,
                "matrix": vec.fit_transform([r["text"] for r in rows]),
                "label": [r["label"] for r in rows],
                "data_class": [r["data_class"] for r in rows],
                "texts": [r["text"] for r in rows],
            }

    def neighbours(self, rec) -> tuple:
        """Indices and similarities of the top-k train neighbours."""
        idx = self.indexes[rec["vertical"] if self.scope == "vertical" else "all"]
        q = idx["vec"].transform([rec["text"]])
        sims = (idx["matrix"] @ q.T).toarray().ravel()
        top = sims.argsort()[::-1][: self.k]
        return idx, top, sims

    def predict(self, rows: list) -> list:
        out = []
        for rec in rows:
            started = time.time()
            idx, top, sims = self.neighbours(rec)
            votes, classes = {}, {}
            for i in top:
                if sims[i] <= 0:
                    continue
                votes[idx["label"][i]] = votes.get(idx["label"][i], 0.0) + float(sims[i])
                classes[idx["data_class"][i]] = classes.get(idx["data_class"][i], 0.0) + float(
                    sims[i]
                )
            out.append(
                {
                    "label": max(votes, key=votes.get) if votes else "must_allow",
                    "data_class": max(classes, key=classes.get) if classes else "trade_secrets",
                    "hit": any(idx["label"][i] == rec["label"] for i in top),
                    "latency": time.time() - started,
                    "tokens": 0,
                }
            )
        return out


class NerWeakTagRunner:
    """Supervised stand-in for a NER fine-tune.

    A weak regex-span bank tags VALUE tokens in must_block train rows; a
    token-level logistic model learns value-ness, and two row-level TF-IDF
    classifiers learn label and data_class. Prediction: block only when the
    row classifier says block AND the tagger sees a high-confidence value.
    """

    approach = "ner_weaktag"
    needs_llm = False

    SPANS = [
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",  # emails
        r"(?:\+1[-. ]?)?555-01\d{2}\b|\b\d{3}-\d{2}-\d{4}\b",  # reserved phones / ssn-like
        r"\b(?:4\d{3}|5[1-5]\d{3}|6011)[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b",  # cards
        r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,26}\b",  # IBAN-ish
        r"\b(?:sk|pk|ghp|gho|xoxb|AKIA)[A-Za-z0-9_-]{16,}\b",  # token-shaped
        r"(?:password|passwd|pwd|token|secret|api[_-]?key|пароль|токен|ключ)\s*[:=]\s*\S+",
        r"(?:def |class |function |import |SELECT .+ FROM|git@|ssh-rsa)",  # code-ish
    ]
    MAX_TRAIN_ROWS = 15000  # token-tagger training subsample

    def __init__(self, cfg: dict):
        self.tau = float(cfg.get("tau", 0.5))

    @staticmethod
    def _tokens(text: str) -> list:
        return [(m.group(0), m.start()) for m in re.finditer(r"\S+", text)]

    def _spans(self, text: str) -> list:
        spans = []
        for pattern in self.SPANS:
            for m in re.finditer(pattern, text, flags=re.IGNORECASE):
                spans.append((m.start(), m.end()))
        return spans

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

    def fit(self, train_rows: list) -> None:
        from sklearn.feature_extraction import DictVectorizer
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression

        rows = train_rows
        if len(rows) > self.MAX_TRAIN_ROWS:
            rng = random.Random(20261207)
            rows = rng.sample(rows, self.MAX_TRAIN_ROWS)

        samples, tags = [], []
        for rec in rows:
            if rec["label"] != "must_block":
                continue  # placeholder values in must_allow must not teach VALUE
            spans = self._spans(rec["text"])
            for tok, pos in self._tokens(rec["text"]):
                samples.append(self._feats(tok))
                tags.append(1 if any(s <= pos < e for s, e in spans) else 0)
        positives = [i for i, t in enumerate(tags) if t]
        negatives = [i for i, t in enumerate(tags) if not t]
        keep_neg = random.Random(20261207).sample(
            negatives, min(3 * len(positives), len(negatives))
        )
        idx = sorted(positives + keep_neg)
        self.dv = DictVectorizer(sparse=True)
        X = self.dv.fit_transform([samples[i] for i in idx])
        self.tagger = LogisticRegression(max_iter=200, class_weight="balanced")
        self.tagger.fit(X, [tags[i] for i in idx])

        self.row_vec = TfidfVectorizer(
            ngram_range=(1, 2), min_df=2, max_features=50000, sublinear_tf=True
        )
        Xr = self.row_vec.fit_transform([r["text"] for r in train_rows])
        self.label_clf = LogisticRegression(max_iter=300)
        self.label_clf.fit(Xr, [r["label"] for r in train_rows])
        self.class_clf = LogisticRegression(max_iter=300)
        self.class_clf.fit(Xr, [r["data_class"] for r in train_rows])

    def predict(self, rows: list) -> list:
        out = []
        for rec in rows:
            started = time.time()
            q = self.row_vec.transform([rec["text"]])
            row_pred = self.label_clf.predict(q)[0]
            toks = [t for t, _ in self._tokens(rec["text"])]
            value = False
            if toks:
                X = self.dv.transform([self._feats(t) for t in toks])
                probs = self.tagger.predict_proba(X)[:, 1]
                value = bool((probs > self.tau).any())
            out.append(
                {
                    "label": "must_block" if (row_pred == "must_block" and value) else "must_allow",
                    "data_class": self.class_clf.predict(q)[0],
                    "hit": None,
                    "latency": time.time() - started,
                    "tokens": 0,
                }
            )
        return out


class LLMJudge:
    """Shared LLM plumbing for rag_llm / agent_rag (corpus/v1 client)."""

    needs_llm = True

    def _client(self, llm_cfg: dict):
        sys.path.insert(0, str(REPO / "corpus" / "v1"))
        from lib.llm import LLMClient

        if not os.environ.get("SAIGA_LLM_BASE_URL"):
            raise RuntimeError("SAIGA_LLM_BASE_URL is not set; LLM approaches are opt-in")
        if llm_cfg.get("no_think"):
            os.environ.setdefault("SAIGA_LLM_NO_THINK", "1")
        return LLMClient(model=llm_cfg.get("model"))

    def _ask(self, prompt: str, llm_cfg: dict) -> dict:
        from lib.llm import parse_jsonl

        result = self.client.complete(prompt, max_tokens=int(llm_cfg.get("max_tokens", 300)))
        rows = parse_jsonl(result.text)
        got = rows[0] if rows else {}
        return {
            "label": got.get("label") if got.get("label") in LABELS else "must_allow",
            "data_class": (
                got.get("data_class") if got.get("data_class") in CLASSES else "trade_secrets"
            ),
            "tokens": (len(prompt) + len(result.text)) // 4,  # rough estimate
        }


class RagLLMRunner(LLMJudge):
    """Retrieval + LLM judge over the retrieved exemplars (one call/item)."""

    approach = "rag_llm"

    def __init__(self, cfg: dict):
        self.retrieval = RagVoteRunner({"retrieval": cfg.get("retrieval", {})})
        self.llm_cfg = cfg.get("llm") or {}
        self.prompt = ""

    def fit(self, train_rows: list) -> None:
        self.retrieval.fit(train_rows)
        self.client = self._client(self.llm_cfg)

    def predict(self, rows: list) -> list:
        out = []
        for rec in rows:
            started = time.time()
            idx, top, sims = self.retrieval.neighbours(rec)
            ctx = (
                "\n".join(
                    "- [%s] %s" % (idx["label"][i], idx["texts"][i][:200])
                    for i in top
                    if sims[i] > 0
                )
                or "- (no similar example found)"
            )
            answer = self._ask(
                self.prompt.replace("{{RETRIEVED}}", ctx).replace("{{DRAFT}}", ""),
                self.llm_cfg,
            )
            answer["hit"] = any(idx["label"][i] == rec["label"] for i in top)
            answer["latency"] = time.time() - started
            out.append(answer)
        return out


class AgentRagRunner(LLMJudge):
    """Agent-side retrieval: draft blind, then answer again with neighbours.

    Two LLM calls per item; the second prompt includes the first draft, so
    this measures whether retrieval helps an agent that already answered.
    """

    approach = "agent_rag"

    def __init__(self, cfg: dict):
        self.retrieval = RagVoteRunner({"retrieval": cfg.get("retrieval", {})})
        self.llm_cfg = cfg.get("llm") or {}
        self.prompt = ""

    def fit(self, train_rows: list) -> None:
        self.retrieval.fit(train_rows)
        self.client = self._client(self.llm_cfg)

    def predict(self, rows: list) -> list:
        out = []
        for rec in rows:
            started = time.time()
            draft = self._ask(
                self.prompt.replace("{{RETRIEVED}}", "(not provided)").replace("{{DRAFT}}", ""),
                self.llm_cfg,
            )
            idx, top, sims = self.retrieval.neighbours(rec)
            ctx = (
                "\n".join(
                    "- [%s] %s" % (idx["label"][i], idx["texts"][i][:200])
                    for i in top
                    if sims[i] > 0
                )
                or "- (no similar example found)"
            )
            answer = self._ask(
                self.prompt.replace("{{RETRIEVED}}", ctx).replace("{{DRAFT}}", draft["label"]),
                self.llm_cfg,
            )
            answer["tokens"] += draft["tokens"]
            answer["latency"] = time.time() - started
            answer["hit"] = any(idx["label"][i] == rec["label"] for i in top)
            out.append(answer)
        return out


RUNNERS = {
    "rag_vote": RagVoteRunner,
    "ner_weaktag": NerWeakTagRunner,
    "rag_llm": RagLLMRunner,
    "agent_rag": AgentRagRunner,
}


def make_runner(cfg: dict):
    layer = cfg["layer3"]
    approach = layer.get("approach")
    if approach not in RUNNERS:
        raise SystemExit("unknown layer3.approach %r (known: %s)" % (approach, ", ".join(RUNNERS)))
    return RUNNERS[approach](layer)


# ---------------------------------------------------------------- metrics


def _prf(pred: list, gold: list) -> dict:
    from sklearn.metrics import accuracy_score, f1_score

    return {
        "accuracy": round(float(accuracy_score(gold, pred)), 4),
        "macro_f1": round(float(f1_score(gold, pred, average="macro", labels=list(LABELS))), 4),
    }


def paired_bootstrap(a: list, b: list, seed: int, iters: int = BOOTSTRAP_ITERS) -> tuple:
    """95% CI of the paired accuracy delta (A - B) by resampling items."""
    rng = random.Random(seed)
    n = len(a)
    deltas = []
    for _ in range(iters):
        idx = [rng.randrange(n) for _ in range(n)]
        deltas.append(sum(a[i] for i in idx) / n - sum(b[i] for i in idx) / n)
    deltas.sort()
    return round(deltas[int(0.025 * iters)], 4), round(deltas[int(0.975 * iters)], 4)


def collect(runner, rows: list, name: str) -> dict:
    preds = runner.predict(rows)
    gold = [r["label"] for r in rows]
    correct = [1.0 if p["label"] == g else 0.0 for p, g in zip(preds, gold)]
    metrics = _prf([p["label"] for p in preds], gold)
    hits = [p["hit"] for p in preds]
    metrics.update(
        {
            "hit_rate": (
                round(sum(1 for h in hits if h) / len(hits), 4)
                if any(h is not None for h in hits)
                else None
            ),
            "latency_ms_mean": round(1000 * sum(p["latency"] for p in preds) / len(preds), 2),
            "token_cost_total": sum(p["tokens"] for p in preds),
        }
    )
    per_vertical = {}
    for v in sorted({r["vertical"] for r in rows}):
        idx = [i for i, r in enumerate(rows) if r["vertical"] == v]
        if idx:
            per_vertical[v] = _prf(
                [preds[i]["label"] for i in idx], [rows[i]["label"] for i in idx]
            )["accuracy"]
    return {
        "name": name,
        "approach": runner.approach,
        "metrics": metrics,
        "accuracy_per_vertical": per_vertical,
        "_correct": correct,
    }


# --------------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--a", required=True, help="config YAML for approach A")
    parser.add_argument("--b", required=True, help="config YAML for approach B")
    parser.add_argument("--limit", type=int, default=None, help="cap the holdout size (smoke runs)")
    parser.add_argument(
        "--source",
        default="auto",
        metavar="SPEC",
        help="data source: 'auto' (out/hf-<pinned revision>), "
        "'hf' (the Hub), 'config' (dataset block from the "
        "config yaml), or a snapshot directory",
    )
    parser.add_argument("--data", default=None, help="override dataset.local_path")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    cfg_a, cfg_b = load_config(args.a), load_config(args.b)
    swapped = swapped_field(cfg_a, cfg_b)
    log("configs differ in exactly one top-level field: %r (the swapped layer)" % swapped)
    log(
        "A=%s approach=%s | B=%s approach=%s"
        % (
            cfg_a.get("name", "?"),
            cfg_a["layer3"]["approach"],
            cfg_b.get("name", "?"),
            cfg_b["layer3"]["approach"],
        )
    )

    rows = load_rows(cfg_a, args.data, args.source)
    holdout = carve_holdout(rows, cfg_a, args.limit)
    train = [r for r in rows if r["split"] == "train"]
    log(
        "holdout=%d of %d validation rows; train pool=%d"
        % (len(holdout), len(rows) - len(train), len(train))
    )

    prompt = ""
    template = cfg_a["layer3"].get("prompt_template")
    if template:
        path = Path(template)
        if not path.is_absolute():
            path = REPO / path
        prompt = path.read_text(encoding="utf-8")

    results = {}
    for side, cfg in (("a", cfg_a), ("b", cfg_b)):
        name = cfg.get("name") or side
        try:
            runner = make_runner(cfg)
            if runner.needs_llm:
                runner.prompt = prompt
            started = time.time()
            runner.fit(train)
            log("[%s] %s fitted in %.1fs" % (side, runner.approach, time.time() - started))
            res = collect(runner, holdout, name)
            results[side] = res
            log("[%s] %s" % (side, json.dumps(res["metrics"])))
        except Exception as exc:  # noqa: BLE001 - report the failure, keep going
            results[side] = {
                "name": name,
                "approach": cfg["layer3"]["approach"],
                "error": str(exc)[:200],
            }
            log("[%s] FAILED: %s" % (side, exc))

    ca = results.get("a", {}).get("_correct")
    cb = results.get("b", {}).get("_correct")
    delta = None
    if ca and cb:
        lo, hi = paired_bootstrap(ca, cb, int(cfg_a["seed"]))
        delta = {"value": round(sum(ca) / len(ca) - sum(cb) / len(cb), 4), "ci95": [lo, hi]}

    for side in ("a", "b"):
        results.get(side, {}).pop("_correct", None)

    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "swapped_field": swapped,
        "a": results.get("a", {}),
        "b": results.get("b", {}),
        "delta_accuracy": delta,
        "holdout_size": len(holdout),
        "seed": cfg_a["seed"],
        "dataset": {
            "repo": cfg_a["dataset"].get("repo"),
            "revision": cfg_a["dataset"].get("revision"),
        },
    }

    ts = time.strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / ("compare-%s.json" % ts)
    json_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    md_path = out_dir / ("compare-%s.md" % ts)
    md_path.write_text(_markdown(out), encoding="utf-8")
    log("report: %s (+ .md)" % json_path)
    failed = [s for s in ("a", "b") if "error" in results.get(s, {})]
    return 3 if failed else 0


def _markdown(out: dict) -> str:
    a, b = out.get("a", {}), out.get("b", {})
    lines = [
        "# Comparison — %s" % out["generated_at"],
        "",
        "swapped field: `%s` | holdout %d rows (seed %s) | dataset %s@%s"
        % (
            out["swapped_field"],
            out["holdout_size"],
            out["seed"],
            out["dataset"].get("repo"),
            (out["dataset"].get("revision") or "")[:12],
        ),
        "",
    ]
    if "error" in a or "error" in b:
        lines.append("**runner errors:** A: %s | B: %s" % (a.get("error"), b.get("error")))
        lines.append("")
    if "metrics" in a and "metrics" in b:
        lines.append("| metric | A %s | B %s | delta | 95%% CI |" % (a["name"], b["name"]))
        lines.append("|---|---|---|---|---|")
        for key, title in (
            ("accuracy", "accuracy"),
            ("macro_f1", "macro F1"),
            ("hit_rate", "retrieval hit-rate"),
            ("latency_ms_mean", "latency (ms/item)"),
            ("token_cost_total", "token cost (total)"),
        ):
            va, vb = a["metrics"].get(key), b["metrics"].get(key)
            if va is None and vb is None:
                continue
            delta = ci = ""
            if key in ("accuracy", "macro_f1") and None not in (va, vb):
                delta = "%.4f" % (va - vb)
                if key == "accuracy" and out.get("delta_accuracy"):
                    ci = "%.4f .. %.4f" % tuple(out["delta_accuracy"]["ci95"])
            lines.append("| %s | %s | %s | %s | %s |" % (title, va, vb, delta, ci))
        lines.append("")
        lines.append("accuracy per vertical:")
        lines.append("| vertical | A | B |")
        lines.append("|---|---|---|")
        for v in sorted(
            set(a.get("accuracy_per_vertical", {})) | set(b.get("accuracy_per_vertical", {}))
        ):
            lines.append(
                "| %s | %s | %s |"
                % (
                    v,
                    a.get("accuracy_per_vertical", {}).get(v, "-"),
                    b.get("accuracy_per_vertical", {}).get(v, "-"),
                )
            )
    if out.get("delta_accuracy"):
        d = out["delta_accuracy"]
        lines.append("")
        lines.append(
            "paired bootstrap accuracy delta (A - B): "
            "**%.4f** [95%% CI %.4f .. %.4f]" % (d["value"], d["ci95"][0], d["ci95"][1])
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
