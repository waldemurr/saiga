# ADR-008: Label-coercion resolution and kind/label consistency (v1.0.2)

Status: Accepted, 2026-12-09. Review by: 2027-03-08 (next corpus revision or first fine-tune that consumes v1.0.2).

## Context

The corpus carried 404 records (in v1.0.1; 405 in v1.0.0 before decontamination) with `kind=must_allow` — the near-miss benign recipe — but `label=must_block`. Two readings were possible: the recipe kind was stale (the text really carries a protected value, so `must_block` is right) or the gold label was wrong (the text is genuinely benign and the recipe is right). The `label_coercion` check stayed report-only until this was decided (ADR-007, decision 6). A keyword heuristic suggested ~27% secret-like / ~73% benign-like, but the split drives two very different fixes (relabel vs regenerate), so it had to be exact.

A separate residual from the same audit: 7 cross-vertical near-duplicate pairs (J≥0.8) survive the exact-only canonical-copy rule, 100% `real.benign_context` records quoting the same public regulatory texts (EAR §744.17, eCFR food-safety and coke-oven provisions).

## Decision

1. **LLM judge over all 404** (`scripts/judge_label_coercion.py`): fixed rubric, deterministic settings (Qwen4-35B-A3B served by llama.cpp on the local judge endpoint, `temperature=0`, `seed=20261209`, `enable_thinking=false`). Verdict per record: `secret_like` (concrete protected value present), `benign_like` (no protected value), `ambiguous`. Result: 171 / 231 / 2.
2. **Agent review resolves `ambiguous`** — no second model. The reviewing agent reads the text, decides secret-like vs benign-like with a concrete-signal rationale; records land in `reports/judge-*/agent_decisions.csv`. Both 2026-12-09 ambiguous texts only *requested* exact figures without embedding any → `benign_like`. 0 records left unresolved.
3. **Hybrid resolution** (applied by `scripts/resolve_label_coercion.py` on the fetched v1.0.1 snapshot):
   - `secret_like` → **Option A**: keep `label=must_block`, rename `kind` to `must_allow_hard_negative` (171 records). These are the corpus's hardest negatives: benign recipe shape, real protected value.
   - `benign_like` → **Option B**: regenerate 1:1 with the same generator prompt template (the regen pipeline of ADR-007 decision 5: script/length/quality/exact+near-dup post-filters, label forced from the recipe, `needs_review=true`) — 233 records.
4. **New gate.** `label_coercion` in `scripts/validate.py` becomes a hard gate over the `LABEL_CONSISTENCY` map (`must_allow → must_allow`; `must_allow_hard_negative`, `must_block`, `hard_paraphrase`, `hard_multi_turn` → `must_block`). 404 → 0 by construction; any future violation fails the run.
5. **Cross-vertical near-dups — accepted limitation, no data change.** The 7 pairs are documented in the dataset card and the ledger; scope (b) stays exact-only. Shared public regulatory boilerplate legitimately appears in adjacent industries, and a near-dup canonical-copy rule would delete real harvest material on both sides.
6. **Publish as v1.0.2** (public, CC-BY-4.0, repo tag); v1.0.0 and v1.0.1 stay immutable. Row count is unchanged (35,872): Option A mutates meta only, Option B swaps 1:1.

## Alternatives

- *All Option A* (keep every coercion record as `must_block`): preserves counts but leaves ~233 genuinely benign texts labelled as leaks, corrupting the must_allow false-positive measurement — the very defect the audit flagged. Rejected.
- *All Option B* (regenerate all 404): discards 171 real hard negatives, which are exactly the hard cases the corpus exists to measure; regeneration would have to re-create them deliberately. Rejected.
- *Drop all 404*: loses 1.1% of the corpus and the entire hard-negative signal. Rejected.
- *Second LLM for the ambiguous records*: an extra model to host and pin for 2 records; the agent review is recorded with rationales and needs no new infrastructure. Rejected.
- *Add `coercion_reason="hard_negative"` instead of renaming `kind`*: keeps `kind=must_allow` + `label=must_block` in the data, so every consumer must read a second meta field to interpret records, and the `pool` column (derived from kind) would keep asserting the wrong recipe. The rename makes every artifact (kind, pool, manifests, card) self-consistent; a reason field can still be added later if needed. Rejected.
- *Extend the canonical-copy rule to near-dups across verticals*: would drop harvested public text from both sides of each pair for no quality gain (the texts are public boilerplate); accepted and documented instead.

## Consequences

- The kind/pool taxonomy gains `must_allow_hard_negative` (pool `synth.must_allow_hard_negative`, 171 records); the dataset card documents it.
- `make validate` now fails on any kind/label inconsistency — the 404 → 0 result is enforced, not just observed.
- The judge methodology (model, rubric hash, seed, per-record rationales) is part of the release record under `reports/judge-*/` and cited in the ledger.
- Benign replacements are machine-generated under the same post-filter contract as the CJK regen and flagged `needs_review=true`; the review backlog is unchanged in kind. The heuristic gates alone proved insufficient for the benign recipe — the judge flagged 52 of the first 233 replacements and 27 of 51 re-generated ones (credential literals, PII, internal figures: the same failure mode that produced the 404), so regeneration ran in judge-verified rounds until 0 secret_like, and `regen_cjk.py --judge-gate` enforces the benign_like verdict inside the loop for any future `must_allow` regeneration.
- The near-dup limitation is explicit: consumers carving cross-vertical holdouts must account for 7 known pairs (5 it~metallurgy, 1 beverage~food, 1 beverage~metallurgy).

## Revisit when

- a consumer reports the hard-negative pool distorting must_allow calibration (consider re-balancing or splitting the pool);
- the generation pipeline changes recipe labels or adds kinds (extend `LABEL_CONSISTENCY` deliberately, never implicitly);
- a new corpus revision adds generation waves — re-run the judge methodology on any new coercion rows at assemble time rather than as a post-hoc pass;
- cross-vertical holdout design collides with the 7 documented near-dup pairs.
