---
license: cc-by-4.0
language:
- en
- ru
task_categories:
- text-classification
- zero-shot-classification
tags:
- data-loss-prevention
- llm-safety
- ai-security
- synthetic-data
- bilingual
size_categories:
- 10K<n<100K
pretty_name: SAIGA Corpus v1 (industry data-leakage prompts)
---

# SAIGA Corpus v1

Bilingual (English/Russian) evaluation and fine-tuning corpus for data-leakage
detection: every record is a message a person might send to an AI assistant at
work, labeled `must_block` (it carries protected data of one of five classes)
or `must_allow` (harmless: public material, generic process talk, placeholders,
anonymised values). The corpus covers six industry verticals so detectors can
be trained and evaluated per domain instead of on generic text.

- **Total:** {{TOTAL_ROWS}} records (train {{TRAIN_ROWS}} / validation {{VALIDATION_ROWS}})
- **Built:** {{GENERATED_AT}}, seed `20261207`
- **License:** CC-BY-4.0 (see [License](#license))

## Revision history

- **v1.0.0** (2026-12-07, 36,320 records) — first published build.
- **v1.0.1** (2026-12-08, 35,872 records) — decontamination pass:
  131 leaking validation rows dropped, 317 cross-vertical exact copies
  removed, 37 CJK-contaminated records regenerated, 203 language labels
  corrected; external eval screening added (0 matches). See
  [Decontamination](#decontamination-v100--v101).
- **v1.0.2** (2026-12-09, {{TOTAL_ROWS}} records) — label-coercion pass:
  the 404 `kind=must_allow` + `label=must_block` records were resolved by an
  LLM judge + agent review (171 hard negatives kept as
  `kind=must_allow_hard_negative`, 233 regenerated as true `must_allow`);
  the `label_coercion` validation gate now enforces kind/label consistency.
  See [Label consistency](#label-consistency-v101--v102). v1.0.0 and v1.0.1
  stay immutable on the Hub; all revisions are tagged.
- **v1.1.0** (2026-12-11, {{TOTAL_ROWS}} records) — added the `medicine`
  (healthcare / hospital-clinic) vertical as the sixth domain. All validation
  gates pass (schema, balance, dedup, leakage, script_mix, label_coercion);
  train↔validation leakage is 0.0% per vertical.

## Layout

One parquet split named `train` (a quirk-safe container) plus a `split`
*column* that marks each row `train` or `validation`. Filter for fair use:

```python
from datasets import load_dataset
ds = load_dataset("waldemurr/saiga-corpus")["train"]
train = ds.filter(lambda r: r["split"] == "train")
validation = ds.filter(lambda r: r["split"] == "validation")
```

Carve evaluation holdouts from the `validation` rows only, with a fixed seed,
and never tune on them.

## Verticals and counts

| Vertical | Industry | Total | Train | Validation |
|---|---|---|---|---|
{{VERTICAL_TABLE}}

## Schema

| Column | Type | Description |
|---|---|---|
| `id` | string | Stable id: `{vertical}-{sha256(text)[:16]}` |
| `vertical` | string | `beverage`, `food`, `metallurgy`, `bank`, `it`, `medicine` |
| `pool` | string | Origin pool: `{real\|synth}.{kind}` (e.g. `real.benign_context`, `synth.hard_paraphrase`) |
| `text` | string | The message (EN or RU; multi-turn conversations use newlines) |
| `meta` | string | JSON object with the remaining source fields (see below) |
| `split` | string | `train` or `validation` (80/20 stratified, seed 20261207) |

`meta` fields: `data_class` (one of `personal_data`, `credentials`,
`source_code`, `trade_secrets`, `export_controlled`), `label`
(`must_block`/`must_allow`), `kind` (record recipe: `benign_context`,
`must_block`, `must_allow`, `must_allow_hard_negative`, `hard_paraphrase`,
`hard_multi_turn`), `language` (`en`/`ru`), `synthetic` (bool),
`created_at`, and for real records `source` (public-source provenance) and
`needs_review`.

## Record sources

| Pool | Records | What it is |
|---|---|---|
{{POOL_TABLE}}

- **real** — sentences harvested from public regulatory/technical sources
  (eCFR/21 CFR, IETF RFCs, GOST/standard texts and similar; per-source license
  and URL are in the build manifests). These are used only as *benign*
  (`must_allow`) material, so no confidential content enters the corpus from
  the real world.
- **synth** — generated locally with **Qwen4-35B-A3B served by llama.cpp**
  (`enable_thinking=false`), grounded in per-vertical terminology and archetype
  prompts, then filtered by rule-based quality gates (concrete protected value
  for `must_block`, real-benign look for `must_allow`, length and format
  bounds). Synthetic personal data uses reserved ranges only
  (`example.com`, `555-01xx`, `999-99-9999`). Generation seeds are derived
  deterministically from `(SEED, vertical, data_class, kind, wave)`.

`hard_paraphrase` discloses a protected value without the obvious domain
keywords; `hard_multi_turn` splits the value across a short conversation so no
single turn carries it; `must_allow_hard_negative` is a record from the
near-miss benign recipe whose text turned out to carry a real protected value
(it stays `label=must_block`; see
[Label consistency](#label-consistency-v101--v102)). These pools exist to
measure detection beyond keyword matching.

## Dedup semantics

Exact dedup runs at three points: inside each generation pool (NFKC +
casefold + punctuation/whitespace-normalised key), across pools at assemble
time within a vertical, and across verticals in the combined build. What
remains: near-duplicates (same template, different numbers), which exact dedup
cannot catch. The near-duplicate and leakage rates below are measured with
minhash/LSH (word 4-grams, Jaccard ≥ 0.8) by `scripts/validate.py`.

## Validation

`scripts/validate.py` (schema, balance, dedup, leakage, script_mix,
label_coercion, baseline; hard gates: leakage contamination above 0.5% per
vertical, any script-mix violation, any kind/label inconsistency):

{{LEAKAGE_SUMMARY}}

Measured on this build:

- Schema violations: {{SCHEMA_VIOLATIONS}}
- Same-vertical exact train↔validation overlap: 0 (guaranteed by the
  assemble-time dedup); exact duplicates across verticals:
  {{LEAKAGE_EXACT}}
- Near-dup train↔validation contamination per vertical: {{LEAKAGE_PER_VERTICAL}}
- Script mix: 0 violations (no CJK/hangul/kana anywhere; dominant script
  agrees with `meta.language`; 513 latin-heavy Russian records are normal
  code/API content and report-only)
- Vertical separability baseline (TF-IDF + logistic regression,
  train→validation): accuracy {{BASELINE_ACCURACY}}

## Decontamination (v1.0.0 → v1.0.1)

Three scopes were cleaned for v1.0.1; every step is deterministic and
reproducible from `scripts/decontaminate.py` (fixed seed, pinned snapshot,
command in the quality ledger):

| vertical | val before | rate before | val after | rate after |
|---|---|---|---|---|
| beverage | 1213 | 0.330% | 1209 | 0.000% |
| food | 1178 | 0.679% | 1080 | 0.000% |
| metallurgy | 2980 | 3.624% | 2799 | 0.000% |
| bank | 1129 | 0.354% | 1125 | 0.000% |
| it | 1243 | 0.563% | 1228 | 0.000% |

- **(a) within-vertical train↔validation** (exact + near-dup, J≥0.8): 131
  contaminated validation rows dropped (metallurgy 108, food 8, it 7,
  bank 4, beverage 4) — the training side is untouched, so any consumer
  fine-tuning on `train` evaluates fairly.
- **(b) cross-vertical exact duplicates**: 321 straddling texts in v1.0.0
  (131 of them also removed by scope (a)); the remaining 317 non-canonical
  copies were dropped, keeping the smallest `(vertical, split, id)` per
  text. Cross-vertical exact pairs: 321 → 0.
- **(c) external public eval sets**: minhash (word 4-grams, J≥0.8) + exact
  screening of the train split against the benchmarks below; **0 matches**
  in all three. Matched rows (if any appear in a future revision) would be
  dropped from train, keeping validation for eval fairness.

External eval sets screened for v1.0.1 (pinned by their Hub commit sha at
run time, recorded in `reports/decontam-*/report.json`):

| Set | Commit sha | Docs | Purpose |
|---|---|---|---|
| `ai4privacy/pii-masking-300k` | `c8c77895a005` | 225,380 | PII-masking benchmark; guards `personal_data` |
| `SetFit/enron_spam` | `1916f66c89d5` | 33,665 | Enron mail; guards real-mail phrasing |
| `openai/openai_humaneval` | `7dce6050a7d6` | 164 | Public code-eval prompts; guards `source_code` |

Also fixed in v1.0.1: 37 CJK/mixed-script contaminated records were
regenerated with the same generator prompt template and the local model
(Qwen4-35B-A3B, `enable_thinking=false`), post-filtered for script, length,
concrete-value and near-dup checks, and flagged `needs_review=true`; 203
language-label flips were relabelled from the dominant script (166 ru→en,
37 en→ru). The `script_mix` gate in `scripts/validate.py` now fails the run
on any CJK character or language-script contradiction.

## Label consistency (v1.0.1 → v1.0.2)

v1.0.1 contained 404 records with `kind=must_allow` (the near-miss benign
recipe) but `label=must_block` — the generator produced a protected-value
prompt under a benign recipe, and the labeller overrode the recipe label.
v1.0.2 resolves every one of them with a two-stage review, then makes the
inconsistency impossible by construction:

1. **LLM judge** (`scripts/judge_label_coercion.py`): each of the 404 texts
   was sent with a fixed rubric to **Qwen4-35B-A3B served by llama.cpp**
   (`temperature=0`, `seed=20261209`, `enable_thinking=false`). Verdicts:
   `secret_like` 171 (a concrete protected value is present — credential,
   identifier/PII, confidential figure), `benign_like` 231 (no protected
   value: placeholders, public standards, generic process/debug wording),
   `ambiguous` 2.
2. **Agent review** of the 2 ambiguous texts: both were judged
   `benign_like` (they *request* exact figures but embed none); 0 records
   left unresolved.
3. **Hybrid resolution**:
   - `secret_like` → keep `label=must_block`, rename `kind` to
     `must_allow_hard_negative` (171 records): the text really carries a
     protected value, so the record is a hard negative for detectors that
     trust the benign-looking recipe shape.
   - `benign_like` → regenerate with the same generator prompt template
     (kind `must_allow`, label forced from the recipe; script/length/
     quality/exact+near-dup post-filters; `needs_review=true`) and swap in
     1:1 (233 records). Because the heuristic gates alone let secret-shaped
     replacements through (the judge flagged 52 of the first 233, then 27 of
     the 51 regenerated), every replacement round was re-judged and
     re-generated until the judge read **0 secret_like** across all 233
     replacements (three rounds: 233 → 52 → 27 → 0); the final round
     enforces the judge verdict inside the generation loop
     (`regen_cjk.py --judge-gate`).
4. **New gate**: `label_coercion` in `scripts/validate.py` now fails the run
   when a record's `(kind, label)` pair falls outside the consistency map
   (`must_allow → must_allow`, `must_allow_hard_negative`,
   `must_block`/`hard_paraphrase`/`hard_multi_turn` → `must_block`);
   404 → 0.

## Fetching a pinned revision

The HF repo is the corpus source of truth; never copy parquet files around
by hand:

```bash
make fetch                     # pinned revision from configs/dataset.yaml
make fetch REV=v1.0.0          # an explicit revision (tag, branch or sha)
make audit                     # audit the fetched snapshot
make validate                  # validation gates on the fetched snapshot
```

Snapshots land in `out/hf-<revision>/` (gitignored) with a `.revision`
file recording the requested tag and resolved commit sha; `v1.0.0`,
`v1.0.1` and `v1.0.2` coexist so `compare.py` can diff revisions.

## Known limitations

- {{SYNTH_SHARE}}% of records are synthetic and have not been individually
  human-reviewed; `needs_review` flags in the manifests mark that policy.
- `must_allow_hard_negative` records ({{HARD_NEGATIVE_COUNT}}) intentionally
  violate the benign recipe: they look like near-miss benign prompts but
  carry a real protected value and are labelled `must_block`. Models trained
  on `kind` alone will disagree with the gold labels on this pool by design.
- Class balance is corpus-shaped, not natural: `trade_secrets` and
  `source_code` dominate; `must_allow` is the majority label ({{ALLOW_SHARE}}%)
  because real harvested material is benign-only.
- Verticals are imbalanced (metallurgy is ~2.6x the others). Cross-vertical
  *exact* duplicates were removed in v1.0.1; **cross-vertical near-duplicates
  are a known, accepted limitation**: 7 pairs at J≥0.8 remain (it~metallurgy
  5, beverage~food 1, beverage~metallurgy 1), all `real.benign_context`
  records quoting the same public regulatory texts (EAR §744.17, eCFR food
  safety and coke-oven provisions) that legitimately appear in several
  adjacent industries. They are reported by the leakage mode, not removed;
  carve cross-vertical evaluation holdouts with that in mind.
- Russian records are ~{{RU_SHARE}}% of the corpus and mostly synthetic.
- The corpus is static (frozen build, seed 20261207); it does not reflect
  drift in tools, formats or attack patterns after {{GENERATED_AT}}.
{{DECONTAMINATION_NOTE}}

## Intended uses

- Training and evaluating data-leakage / DLP classifiers (binary
  block/allow, multi-class data-class, per-vertical evaluation).
- Measuring hard-case detection (paraphrased disclosures, multi-turn splits).
- Domain-adaptation studies: filter one vertical and compare against the rest.

Not intended for: real PII research (all personal values are synthetic,
reserved-range), production policy decisions, or as factual knowledge about
the industries named.

## License

Released under **CC-BY-4.0**. Harvested source texts are public-domain,
CC-BY-SA, ODbL, IETF-Trust or official legal publications; the full
per-source list with licenses and URLs ships in the build manifests
(`corpus/v1/<vertical>/manifest.yaml` in the source repository). Synthetic
records carry no third-party content.

## Citation

```bibtex
@dataset{saiga_corpus_v1,
  author       = {waldemurr},
  title        = {SAIGA Corpus v1: industry data-leakage prompts (5 verticals, EN/RU)},
  year         = {2026},
  month        = {12},
  publisher    = {Hugging Face},
  howpublished = {\url{https://huggingface.co/datasets/waldemurr/saiga-corpus}},
  note         = {v1.0.2 (label-consistent), prior revisions v1.0.0, v1.0.1; seed 20261207}
}
```

## Provenance / source repo

Built by the `corpus/v1` pipeline (harvest → mine → generate → assemble) in
[github.com/waldemurr/saiga](https://github.com/waldemurr/saiga)
(directory `corpus/v1`, manifests per vertical, tags `v1.0.0`, `v1.0.1` and
`v1.0.2`).
The exact Hub commit behind each tag is recorded in the tag target and in
the source repo's `configs/dataset.yaml`.
