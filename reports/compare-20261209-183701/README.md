# Layer-2 comparison — 2026-12-09 (Task 6 / ADR-009)

Six detection-layer candidates measured on ONE deterministic holdout under a
4-vCPU budget. Primary artifacts: [table.md](table.md) (summary + drift table
+ mechanical rationale), [results.csv](results.csv) (per-vertical detail),
`raw/` (per-candidate perf JSON, verbatim predictions, child stdout, env,
commands). See [ADR-009](../../docs/adr/ADR-009-layer-2-comparison-harness.md)
for the contract (fixed before any run).

## Result headline

**F_distill (TextCNN student, 1.57M params) is the recommended layer-2
approach for the 4-vCPU deployment**: best block-F1 (0.925), essentially free
latency (p50 0.2 ms, p95 0.3 ms, 5,090 rec/s on the pinned cores), smallest
RAM footprint (846 MB peak), 6.6 MB artifact, 0.9 s cold start.

**B_emb (frozen multilingual MiniLM + logistic head) is the runner-up and the
best pure generalizer**: F1 0.921 with hard_paraphrase F1 0.977 (the highest
expression-drift number measured anywhere), 92 rec/s at p95 40 ms.

All six candidates passed the pre-run deployability rule (p95 ≤ 1,000 ms,
peak RSS ≤ 4,096 MB) — nobody is "not deployable"; the gaps are in quality
and headroom, not feasibility.

## Reading the numbers

| rank | candidate | block F1 | P | R | hard_para F1 | hard_multi F1 | p50/p95 ms | rec/s | RSS MB |
|---|---|---|---|---|---|---|---|---|---|
| 1 | F_distill | 0.925 | 0.973 | 0.882 | 0.951 | 0.908 | 0.2/0.3 | 5089.6 | 846 |
| 2 | B_emb | 0.921 | 0.926 | 0.917 | 0.977 | 0.916 | 23.4/40.1 | 92.4 | 1684 |
| 3 | A_jev | 0.694 | 0.986 | 0.536 | 0.721 | 0.647 | 0.5/0.7 | 1590.4 | 900 |
| 4 | E_presidio | 0.602 | 0.546 | 0.671 | 0.828 | 0.746 | 6.0/9.5 | 101.8 | 1780 |
| 5 | D_gliner | 0.490 | 0.706 | 0.375 | 0.555 | 0.522 | 295.9/385.7 | 10.5 | 3477 |
| 6 | C_ner | 0.463 | 0.975 | 0.303 | 0.505 | 0.389 | 40.8/65.1 | 78.2 | 1453 |

- **The student beat its teacher (0.925 vs 0.463) — and that is the single
  most important finding for the next task.** C_ner (DistilBERT token
  classifier) is precision-locked (0.975) but recall-starved (0.303): its
  sentence decision gates on weak-span token probabilities, so it only finds
  values the SPANS bank can regex — the bank's blind spots become C's blind
  spots. F_distill trains on ROW-level hard labels + the teacher's soft
  probabilities, which escapes the span gate. Consequence for the production
  T2 fine-tune: train on row-level labels (the F/B recipe), not span-gating
  (the C recipe).
- **A_jev (production baseline today)** is precision-perfect (0.986) but
  misses ~46% of block rows; it remains a fine fast pre-filter, not the
  detector.
- **E_presidio trades precision for recall** (0.546/0.671) and collapses on
  metallurgy (F1 0.347 — numeric spec/standard texts trip the patterns); its
  hard-pool F1 (0.828/0.746) shows the pattern+NER stack generalizes over
  paraphrase better than the supervised-from-weak-spans approaches — at a
  false-positive cost. Also ~30× cheaper than the 37.6 ms/doc service figure
  because holdout texts are short (~160 chars p50).
- **D_gliner is deployable but heavy**: 386 ms p95, 3.5 GB peak RSS, 2.3 GB
  model on disk for F1 0.490. Its zero-shot label list is confirmed weak on
  recall (0.375). Keep it as an *entity-drift tool* (add types at inference,
  zero training), not as the primary detector.
- **Per-vertical spread**: F_distill is the most uniform (0.905–0.949);
  B_emb dips only on metallurgy (0.853); D_gliner (0.349) and E_presidio
  (0.347) collapse on metallurgy.

## Declared drift adaptability vs measured expression drift

The drift table in table.md was pinned in the configs before the run; the
hard-pool F1s measure actual paraphrase/multi-turn generalization:

- Confirmed: **B_emb "good"** (0.977 hard-paraphrase — best in class);
  **F_distill measured better than its declared "medium-weak"** (0.951/0.908
  — teacher soft labels carry more generalization than expected).
- Contradicted: **D_gliner declared "good" expression drift**, measured
  0.555/0.522 — semantic span matching did not deliver paraphrase robustness
  at this model scale. Entity-type adaptability (instant label-list edit)
  remains its real, unmeasured-here strength.
- A_jev / E_presidio declared "weak" — A measured mid (0.721/0.647; TF-IDF
  memorizes the pool's phrasing), E measured high (0.828/0.746) but its
  overall precision shows what that costs elsewhere.

## Adaptation cost summary

- A_jev: ~0.2 h CPU per re-fit; new entity types need a hand-written regex.
- B_emb: ~0.1 h CPU (head only); no new entity types beyond linear probing.
- C_ner: ~0.5 h GPU per round; new entity types need re-training.
- D_gliner: zero training; new entity types = config edit at inference.
- E_presidio: zero training; new entity types = new PatternRecognizers.
- F_distill: ~0.7 h GPU+CPU re-distillation; inherits the teacher's taxonomy.

## Reproduction

```bash
make fetch && make compare-env     # snapshot + .venv-l2 (see raw/env.json)
make compare-carve                 # holdout.json (seed 20261209, n=1500)
make compare                       # this report (fits skipped via config hash)
# exact per-candidate children: raw/commands.txt
```

Fits: A 4.4 s, B 38.3 s, C 864.2 s, D 6.1 s (cache warm), E 0 s, F 148.3 s
(CPU; the GPU was occupied by an unrelated service — fitting is not the
deployment constraint). Environment: `adapters/requirements-l2.txt`
(python 3.11, torch 2.11.0+cu128 installed for fit; inference CPU-only).

Commits: harness `a8d4300` (+ `214a6ee`), run artifacts + ledger: see
docs/quality/ledger.yaml Q-030/Q-031.
