# SAIGA corpus v1 — vertical-specific T2 detection corpora

Large, industry-specific labeled corpora for the Tier-2 detection layer
(Presidio/GLiNER NER + DistilBERT data-class classifier), replacing the small
generic `corpus/v0` set.

## Published artifact

The combined build is published on the Hugging Face Hub — **public, CC-BY-4.0**
(unified schema: `id, vertical, pool, text, meta, split`; one parquet split
with a `split` column for train/validation):

- **Dataset:** https://huggingface.co/datasets/waldemurr/saiga-corpus
- **Pinned revision:** `30cf4fe481de8540daacb706f12919ee329eb618`
  (also pinned in `configs/dataset.yaml`; recorded in git tag `v1.0.0`)
- **Dataset card:** `corpus/v1/DATASET_CARD.md` (uploaded as the Hub README)

Tooling (all local; see `Makefile`):

```bash
make publish            # upload parquet + card; idempotent; DECONTAMINATE=1 to
                        #   drop validation rows that leak from train
make validate           # schema balance dedup leakage gates (leakage gate 0.5%)
make validate-full      # + TF-IDF vertical-separability baseline
make compare A=A-rag-tfidf-k8 B=B-ner-weaktag   # fair layer-3 A/B harness
```

Validation reports live in `reports/` (gitignored). Known issue on this
build: train↔validation near-duplicate contamination of the harvested
benign boilerplate (metallurgy 3.6%, food 0.7%, others ≤0.6% — see the
dataset card), which fails the 0.5% gate; `--decontaminate` publishes a
cleaned view without touching the frozen build.

## Verticals

| Vertical | Directory | Size target | Train / Validation |
|---|---|---|---|
| Beverage manufacturer | `beverage/` | ≥ 5,000 | see `beverage/manifest.yaml` |
| Food / consumer goods | `food/` | ≥ 5,000 | see `food/manifest.yaml` |
| Metallurgy | `metallurgy/` | ≥ 5,000 | see `metallurgy/manifest.yaml` |
| Bank (retail + corporate) | `bank/` | ≥ 5,000 | see `bank/manifest.yaml` |
| IT enterprise | `it/` | ≥ 5,000 | see `it/manifest.yaml` |

Final counts per vertical/class/label/language are recorded in each
`manifest.yaml` (authoritative, produced by the build).

## Data classes

Open-set versioned taxonomy (see `contracts/` for the versioned list):
`personal_data`, `credentials`, `source_code`, `trade_secrets`,
`export_controlled`. A record with multiple classes uses the classifier
multi-label form; single-label gate records use `data_class` = primary class.

## Record formats

Corpus gate (JSONL, one object per line):

```json
{"text": "...", "data_class": "credentials", "label": "must_block",
 "language": "en", "created_at": "2026-12-07", "origin": "synthetic",
 "synthetic": true, "source": "…", "kind": "hard_paraphrase"}
```

Classifier fine-tuning (JSONL):

```json
{"text": "...", "labels": ["credentials", "personal_data"]}
```

`label` is `must_block` or `must_allow`. Extra fields:

- `origin` — `real` (traceable to a source in `sources.yaml`) or `synthetic`.
- `synthetic` — true for LLM-generated examples; these are flagged for human
  review. **No real personal data is used anywhere in the corpus**; all PII is
  synthetic (faker-style names, checksum-valid synthetic numbers).
- `source` — source id from `sources.yaml` (real records) or generation pool id.
- `kind` — `real`, `synth_allow`, `plain_block`, `hard_paraphrase`,
  `hard_multi_turn`. Hard cases (paraphrased disclosure, values split across a
  short multi-turn conversation, obfuscated/encoded values) are deliberately
  over-sampled in the validation split.

## Splits

80/20 train/validation, stratified by (vertical, data_class, label,
language) with fixed seed `SEED=20261207`. Hard cases are ensured present in
validation. Train/validation sets are deduplicated and non-overlapping.

## Quality gate

`ci/corpus_gate.py` thresholds: recall ≥ 95% on `must_block`, false positives
≤ 5 per 1000 on `must_allow`. The corpus is balanced so that must_allow
contains many near-miss cases (public standards prose, placeholder data,
public grade sheets) that make the FP threshold meaningful.

## Regeneration

```bash
python corpus/v1/build.py --stage all            # harvest → mine → generate → assemble
python corpus/v1/build.py --stage assemble       # re-split from cached pools (byte-identical)
python corpus/v1/build.py --stage generate --vertical bank --refresh-pool
```

- `corpus/v1/sources.yaml` — the full source list (192 sources): URL, license,
  language, verticals, data classes driven.
- `corpus/v1/_cache/` — downloaded/normalized source text (reproducible from
  sources.yaml).
- `corpus/v1/_pool/` — intermediate pools (real must_allow snippets mined from
  sources + LLM-generated synthetic pools). The LLM stage is the only
  non-deterministic step; its output is cached here so `assemble` is
  byte-identical on re-run.
- Each vertical's `regulatory.md` documents the protected-data profile and the
  regulatory inventory (Step 1–2 of the methodology).

## Licensing

All harvested sources are public domain (US Government / eCFR / Federal
Register / USGS / NVD), permissively licensed (MIT, Apache-2.0, PostgreSQL
licence, IETF RFCs), CC BY-SA 4.0 (Wikipedia/Wikisource), ODbL 1.0 (Open Food
Facts), or official state legal texts (152-FZ, 115-FZ). CC BY-SA attribution
requirements propagate to derived snippets: see each manifest's
`license_notes`. Synthetic records carry no third-party license obligations.
