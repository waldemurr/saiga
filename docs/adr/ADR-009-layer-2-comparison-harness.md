# ADR-009-layer-2-comparison-harness

## Status
Accepted

## Context
Layer 2 (detection layer) has six candidate approaches and the deployment
budget is tight: layer 1+2 must fit **4 vCPU (CPU-only) for the whole
stack**. Before committing to a fine-tune (the production T2 task), we need
a measured answer to "which layer-2 approach is best under a 4-vCPU budget
and which adapts best to drift" — measured, not argued. Corpus v1.0.2
(`48eee15`, 35,872 rows, 28,431/7,441 train/validation) is gate-green, so
the comparison can run on stable labels.

Candidates:

| ID | Approach | Implementation |
|---|---|---|
| A_jev | Existing rule/statistical baseline ("JEV") | Weak-tag regex SPANS bank + TF-IDF/logistic tagger and row classifier (the production `NerWeakTagRunner` pipeline, ported 1:1 into `adapters/a_jev.py`) |
| B_emb | Embedding + classifier head | Frozen `paraphrase-multilingual-MiniLM-L12-v2` + LogisticRegression |
| C_ner | NER fine-tune | `distilbert-base-multilingual-cased` token classification on weak spans |
| D_gliner | Zero-shot NER | `urchade/gliner_multi-v2.1`, taxonomy as a natural-language label list |
| E_presidio | Industrial baseline | Presidio AnalyzerEngine + spaCy en/ru sm + pattern recognizers |
| F_distill | Distilled small model | ~3.0M-param TextCNN student distilled from C's soft probabilities (C and F are measured together by design) |

## Decision
A single harness, `scripts/compare.py`, owns the whole contract. The
following was fixed **before any holdout scoring**:

1. **Holdout** (Task 1 contract). Carved from the **validation split only**:
   seed `20261209`, n=1,500 (~20% of 7,441; ≈±1.5 pp binomial CI around F1),
   stratified vertical×label with largest-remainder allocation,
   pool-proportional within strata, `needs_review` rows excluded (8 rows,
   labels under review). Ids + method + dataset pins frozen in
   `configs/compare/holdout.json`. Every run recomputes the carve from the
   pinned snapshot and aborts on any mismatch — the holdout cannot silently
   drift, and it is never reused for tuning.
2. **Metrics.** Block-class (must_block = positive) precision/recall/F1:
   overall, per vertical (bank/beverage/food/it/metallurgy), and separately
   on the all-must_block hard pools `synth.hard_paraphrase` (406 rows) and
   `synth.hard_multi_turn` (232 rows). Perf, per candidate in an isolated
   child process pinned to 4 cores (`taskset -c 0-3`): cold start
   (spawn → loaded+warmed), latency p50/p95 per record at 1 thread / batch 1,
   throughput with 4 worker threads, peak RSS = child VmHWM, model size on
   disk. Ops: pip deps, license, quantization availability (declared, not
   measured), fit wall time.
3. **Fairness.** All six configs share `dataset`, `holdout`, `seed`,
   `threads`, `metrics`, `fit.max_train_rows` — verified before anything
   runs; only the `layer2` block (and candidate metadata) may differ. Text
   reaches every adapter verbatim; the label mapping is the single shared
   `must_block→block / must_allow→allow`. Fit budgets: ≤15,000 train rows
   per candidate from its eligible set (A/B/F: all rows; C: must_block rows
   — weak spans only exist there).
4. **CPU environment.** Eval children: 4 pinned physical cores of the
   Ryzen 9 9950X (no GPU), `OMP/MKL/OPENBLAS=1` at spawn for the latency
   pass, switched to 4 via threadpoolctl/torch.set_num_threads for the
   throughput pass, `HF_HUB_OFFLINE=1`. The fit stage may use the GPU
   (RTX 5090, torch cu128) — the constraint applies to inference.
   Environment frozen in `adapters/requirements-l2.txt` (py3.11 venv,
   `make compare-env`).
5. **Deployability rule (fixed pre-run).** A candidate is deployable on
   4 vCPU iff **p95 ≤ 1,000 ms AND peak RSS ≤ 4,096 MB**; otherwise it is
   reported "not deployable on 4 vCPU" with the failing number, never
   dropped.
6. **No tuning on the holdout.** Thresholds/hyperparameters are pinned in
   `configs/compare/*.yaml` before scoring; config hashes are recorded in
   fit artifacts, and drift-adaptability claims + retrain costs are
   declared in the configs (so they precede the results they explain).

Tooling moves: the legacy layer-3 A/B harness moved verbatim to
`scripts/compare_l3.py` (`make compare-l3 A= B=`); `make compare` now runs
the six-candidate layer-2 comparison; `make compare-carve`, `make
compare-fit C=<name>`, `make compare-env` support the stages.

Candidate-level deviations from the task-spec examples (recorded, not
silent): B uses a multilingual encoder because the corpus is 79% en / 21%
ru (bge-small-en would miss the RU fifth); A's port uses the harness seed
20261209 (legacy code used 20261207) and fits its row classifiers on the
same 15k-row subsample as the tagger; C trains only on must_block rows
(must_allow placeholders must not teach VALUE — the existing convention).

## Alternatives
- **Tune per candidate on the holdout** (grid thresholds post-hoc):
  rejected — turns the holdout into a training set; the comparison would
  overfit to 1,500 rows.
- **Share one process for all candidates** (fast, no per-candidate
  isolation): rejected — peak RSS and cold start would be meaningless;
  threads from one candidate would bleed into another's latency pass.
- **Score on GPU**: rejected — the deployment budget is CPU-only; GPU
  numbers would not answer the question.
- **Drop candidates that exceed the budget**: rejected — the spec (and the
  point) is to show the gap; E_presidio is expected to be slow and stays in
  the table with its number.
- **bge-small-en for B**: rejected — English-only encoder on a 21% RU
  corpus would under-measure B; multilingual MiniLM is the honest variant.

## Consequences
Positive: one command (`make compare`) reproduces every number from a
config; the holdout contract is self-verifying; C vs F quantifies the
distillation trade-off under the real budget; the drift table gives the
owner adaptability costs next to quality/speed for the production decision.

Negative: thresholds are defaults (0.5) — candidates with a different
optimal operating point may look worse than a tuned deployment would (no
post-hoc tuning was allowed); hard-pool metrics inherit the weak-span bank's
biases (all supervised candidates learn from it); fit determinism is
approximate on GPU (weights vary slightly across runs; eval is deterministic
given weights).

Migration: none — the harness is additive; the legacy layer-3 harness keeps
working under its new name.

## Revisit when
- The production T2 fine-tune (next task) starts — its config must reuse
  this holdout untouched.
- A new corpus revision lands — re-carve (new seed revision) and re-run.
- A 7th candidate is proposed — add `configs/compare/X_*.yaml` + an
  `adapters/` module implementing the three-call contract; fairness
  enforcement is automatic.
- Deployment budget changes (GPU tier, more vCPU) — re-run to re-rank;
  the fixed p95/RSS rule must be re-declared in the new report.
