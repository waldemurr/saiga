# Layer-2 comparison — 2026-12-09 18:50 +03

Contract: dataset `waldemurr/saiga-corpus@v1.0.2` (commit `48eee154641ca196c07190bd2aef9a95e2a2a720`), holdout 1500 rows carved from the validation split (seed 20261209, stratified vertical×label, needs_review excluded), identical for every candidate.
Environment: eval children pinned to 4 cores (`taskset -c 0-3`); latency pass 1 thread / batch 1; throughput pass 4 worker threads; peak RSS = child VmHWM. Fit stage ran separately (GPU allowed).
Deployability rule (fixed pre-run): **p95 ≤ 1000 ms AND peak RSS ≤ 4096 MB** on the pinned cores.

| Approach | F1 block | P block | R block | per-vertical F1 | hard_paraphrase F1 | hard_multi_turn F1 | p50/p95 (ms) | rec/s | peak RSS (MB) | model (MB) | cold start (s) | license | 4-vCPU deploy |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A_jev | 0.694 | 0.986 | 0.536 | 0.639–0.755 | 0.721 | 0.647 | 0.5/0.7 | 1590.4 | 900 | 3.0 | 0.9 | n/a (repo code; sklearn BSD-3) | **yes** |
| B_emb | 0.921 | 0.926 | 0.917 | 0.853–0.948 | 0.977 | 0.916 | 23.4/40.1 | 92.4 | 1684 | 479.7 | 3.2 | Apache-2.0 (model card) | **yes** |
| C_ner | 0.463 | 0.975 | 0.303 | 0.410–0.561 | 0.505 | 0.389 | 40.8/65.1 | 78.2 | 1453 | 541.9 | 2.5 | Apache-2.0 (model card) | **yes** |
| D_gliner | 0.490 | 0.706 | 0.375 | 0.349–0.543 | 0.555 | 0.522 | 295.9/385.7 | 10.5 | 3477 | 2311.7 | 5.2 | MIT (model card) | **yes** |
| E_presidio | 0.602 | 0.546 | 0.671 | 0.347–0.732 | 0.828 | 0.746 | 6.0/9.5 | 101.8 | 1780 | 61.7 | 4.4 | MIT (presidio) / LGPL-3.0 (spaCy models) | **yes** |
| F_distill | 0.925 | 0.973 | 0.882 | 0.905–0.949 | 0.951 | 0.908 | 0.2/0.3 | 5089.6 | 846 | 6.6 | 0.9 | n/a (trained in repo); teacher Apache-2.0 | **yes** (best F1, fastest, highest throughput) |

### Drift adaptability (declared per config before the run)

| Approach | data-distribution drift | entity-type drift | expression drift | retrain cost |
|---|---|---|---|---|
| A_jev | Re-fit TF-IDF/logreg on new train data; weak spans make relabeling cheap (no manual labels needed). | Add regexes to the SPANS bank + re-fit tagger. The pattern bank is hand-maintained: a new entity shape needs a human-written rule first. | Weak -- TF-IDF surface features and regex spans; paraphrases that avoid the lexicon/regex hits are missed by construction. | ~0.2 h CPU (TF-IDF + 3 logistic fits, 15k rows) |
| B_emb | Re-fit the logistic head on new data (~15 min CPU); the frozen encoder never changes, so vocabulary/domain shifts are absorbed by the head only. | Head re-fit with labels derived from the (extended) weak-span bank; no new entity types are learnable beyond what the encoder embedding separates linearly. | Good -- multilingual sentence embeddings are paraphrase-robust; wording changes that keep semantics land near the same embedding region. | ~0.1 h CPU (15k embeddings + logistic head) |
| C_ner | Incremental fine-tune on new weak-span rows (~0.5 h GPU per round); needs the span bank to label the new data first. | Extend the SPANS bank + full re-train; new entity TYPES need either new label ids (re-head) or a re-mapping -- not changeable at inference. | Medium -- contextual token classification generalizes past exact lexical overlap better than TF-IDF/regex, but was trained on the same weak-span notion of VALUE. | ~0.5 h GPU / ~6 h CPU (2 epochs x ~11k rows) |
| D_gliner | None required (zero-shot); domain vocabulary is matched semantically. Optional few-shot examples per type if recall degrades. | Instant -- edit the label list in this config; no training, effective at the next inference call. This is the candidate's headline property. | Good -- semantic span matching generalizes over paraphrased expressions of the same entity type. | 0 (none -- zero-shot) |
| E_presidio | No training; new domains need new deny-lists/patterns. spaCy NER swap (sm -> trf) is a config change, not a fit. | Add PatternRecognizers or entity mappings; hand-maintained like A's bank, but reuse the presidio recognizer ecosystem. | Weak -- pattern + statistical NER surface matching; paraphrases that defeat the patterns and confuse the NER are missed. | 0 (none -- static patterns + stock NER) |
| F_distill | Re-run distillation from the (re-trained) teacher; the student itself is cheap to re-fit but inherits every teacher blind spot. | Inherits the teacher's taxonomy; new entity types arrive only after the teacher is re-trained and the student re-distilled. | Medium-weak -- convolutions over surface tokens, but teacher soft labels carry some of the teacher's contextual generalization. | ~0.7 h GPU+CPU (teacher inference 15k rows + 3 TextCNN epochs) |

### Deployability rationale (mechanical)

- **A_jev**: deployable on 4 vCPU; F1 0.694 (hard-pool F1 0.721/0.647), p50/p95 0.5/0.7 ms, 1590.4 rec/s, 900 MB, cold start 0.9 s.
- **B_emb**: deployable on 4 vCPU; F1 0.921 (hard-pool F1 0.977/0.916), p50/p95 23.4/40.1 ms, 92.4 rec/s, 1684 MB, cold start 3.2 s.
- **C_ner**: deployable on 4 vCPU; F1 0.463 (hard-pool F1 0.505/0.389), p50/p95 40.8/65.1 ms, 78.2 rec/s, 1453 MB, cold start 2.5 s.
- **D_gliner**: deployable on 4 vCPU; F1 0.490 (hard-pool F1 0.555/0.522), p50/p95 295.9/385.7 ms, 10.5 rec/s, 3477 MB, cold start 5.2 s.
- **E_presidio**: deployable on 4 vCPU; F1 0.602 (hard-pool F1 0.828/0.746), p50/p95 6.0/9.5 ms, 101.8 rec/s, 1780 MB, cold start 4.4 s.
- **F_distill**: deployable on 4 vCPU; F1 0.925 (hard-pool F1 0.951/0.908), p50/p95 0.2/0.3 ms, 5089.6 rec/s, 846 MB, cold start 0.9 s.

Quality metric: block-class P/R/F1 (must_block = positive) on the shared holdout; hard pools are all-must_block subsets scored the same way.
Reproduce: `make compare-carve && make compare` (per-candidate fits: `make compare-fit C=<name>`); raw decisions + perf in `raw/`.
