# ADR-007: Corpus decontamination and revision strategy (v1.0.1)

Status: Accepted, 2026-12-08. Review by: 2027-03-08 (next corpus revision or first fine-tune that consumes v1.0.1).

## Context

Corpus v1.0.0 (36,320 records, published to `waldemurr/saiga-corpus`) failed its own gates after the first full audit:

- train↔validation near-dup contamination above the 0.5% gate in three verticals (metallurgy 3.624%, food 0.679%, it 0.563%);
- 321 exact texts straddling verticals and splits;
- 37 synth records with CJK/mixed-script contamination (schema passed, script did not);
- 405 label-coercion records (`kind=must_allow`, `label=must_block`) of unclear provenance;
- the local parquet snapshot was deleted, so no audit/validate/compare run could be reproduced from the source of truth — and the pinned revision `v1.0.0` was recorded in git but never created as a tag on the Hub.

## Decision

1. **Source of truth.** The HF repo is the only corpus source. `scripts/fetch_hf.py` (`make fetch [REV=…]`) materializes a pinned revision into `out/hf-<revision>/` (gitignored) and writes `.revision` with the requested tag and resolved commit sha; audit/validate/compare default to the fetched snapshot. Revisions coexist so two versions can be compared. Data never enters Git; `configs/dataset.yaml` pins the current tag.
2. **Within-vertical leakage — drop the contaminated validation rows.** Exact + near-dup (word 4-gram minhash, J≥0.8) train↔validation overlap is broken by dropping the *validation* side (131 rows). Every vertical reaches 0.0%; the training side is untouched, so any consumer fine-tuning on `train` evaluates fairly.
3. **Cross-vertical exact straddles — deterministic canonical copy.** A text present in several verticals keeps one row, the smallest `(vertical, split, id)`; the other copies are dropped (317). The rule is mechanical, reproducible and needs no semantic judgement.
4. **External eval-set screening (new release gate).** The train split is screened (exact + minhash J≥0.8) against a reviewed list of public benchmarks; matches would be dropped from train, validation kept for eval fairness. Set list for v1.0.1: `ai4privacy/pii-masking-300k` (PII), `SetFit/enron_spam` (Enron mail), `openai/openai_humaneval` (code); each pinned by its Hub commit sha in `reports/decontam-*/report.json`. v1.0.1 measured 0 matches.
5. **CJK fix — regenerate, not delete.** Flagged records are regenerated with the *same* generator prompt template (count=1, style examples from accepted same-vertical records) and the local model (Qwen4-35B-A3B, `enable_thinking=false`), then post-filtered: script match, length bounds, concrete-value check for `must_block`, exact + near-dup checks. Replacements are flagged `needs_review=true`. Language-label flips (dominant script contradicting `meta.language`) are relabelled deterministically.
6. **Gates.** `script_mix` is a hard gate in `scripts/validate.py` (fail on any CJK character or language-script contradiction; latin-heavy Russian is report-only, being normal code/API content). `label_coercion` is report-only until its root cause is decided (see ledger hypotheses). CI runs the gates against the pinned revision.
7. **Immutability.** v1.0.0 stays untouched on the Hub (tag → `30cf4fe4`); the cleaned build is published as tag `v1.0.1` (→ `42818ee3`). Every fix lands in the quality ledger as a `verified` finding whose test is the failing validate.py subcommand.

## Alternatives

- *Re-split contaminated validation rows into train* (instead of dropping): keeps the data, but a moved row's near neighbours stay in validation, so new train↔val pairs can appear and the fix needs iterating; it also inflates train with eval-shaped rows. Rejected.
- *Drop the train-side twins* (instead of the validation rows): preserves eval size but mutates the training data every consumer trains on, and the published train/manifests drift from what the corpus card describes. Rejected — the eval set is the contract, train is the commodity.
- *Reassign straddling rows to one vertical* (instead of dropping): preserves counts but silently misattributes boilerplate to a vertical it was not built for; drop + documented rule is simpler to reproduce. Rejected.
- *Edit v1.0.0 in place* on the Hub: breaks reproducibility for anyone who pinned the revision and violates the immutability contract. Rejected — publish a new tag instead.

## Consequences

- Totals shrink: 36,320 → 35,872 (train 28,431, validation 7,441); metallurgy validation 2,980 → 2,799. Floor gate (≥5,000 per vertical) still passes.
- `make validate` passes end-to-end for the first time (leakage + script_mix green), and CI now enforces the same gates on the published artifact.
- The external set list is now part of the release process: every future revision re-runs the screening and records per-set contamination in the report and dataset card.
- Generation code stays in the repo but is no longer the validation path; `corpus/v1/all` is a build *output*, with the Hub revision authoritative.
- Residuals carried into the next revision (ledger hypotheses): 405 label-coercion records, ~336 cross-vertical near-dup pairs, latin-dominant ru record shape.

## Revisit when

- the label-coercion hypothesis resolves (fix generator vs policy decision);
- a new external benchmark is adopted for the screening list, or a screening match appears;
- a new corpus revision (v1.1) adds generation waves — the canonical-copy and leakage rules must be re-applied at assemble time rather than as a post-hoc pass;
- a consumer reports that metallurgy's smaller validation split underpowers per-vertical evaluation.
