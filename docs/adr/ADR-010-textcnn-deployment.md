# ADR-010-textcnn-deployment

## Status
Accepted

## Context
The layer-2 comparison harness (ADR-009) identified TextCNN (candidate F) as the optimal T2 detector for deployment on 4 vCPU:
- **F1**: 0.925 on holdout (seed 20261209, n=1,500)
- **p95 latency**: 0.3ms (well under 1,000ms budget)
- **Peak RSS**: 6.3MB (well under 4,096MB budget)
- **Model size**: 6.3MB (textcnn.pt)
- **No transformers dependency**: pure PyTorch

The current T2 stack (server.py) has a stub `detect_t2_stub()` that returns no findings. We need to wire TextCNN as a production detector to complete the T2 tier.

**Constraints:**
- Must use the F_distill model from corpus/models/compare/F_distill/
- Must preserve passthrough mode when model is missing (fail-mode A4)
- Must be selectable via T2_BACKEND env var (textcnn|distilbert|off)
- Must integrate into the existing /detect contract (contracts/v0/detect.schema.json)
- Must appear in DetectorStatus.covered_classes for Go backend fingerprinting

**Why TextCNN over other candidates:**
- C_ner (DistilBERT) requires transformers, is too slow (p95 ~ 3ms) and too large (~420MB)
- D_gliner (GLiNER) is also transformers-based and slower
- B_emb (MiniLM) is good but not as fast as TextCNN
- E_presidio is a rule-based baseline, not a trainable model
- A_jev is legacy and not trained on the corpus

## Decision
Wire TextCNN as a mandatory T2 detector stage in the detection service, with the following design:

1. **New detector file**: `detection/detectors/t2_textcnn.py`
   - Implements `TextCNNDetector` class mirroring `T2Classifier` interface
   - Loads textcnn.pt + vocab.json + student_config.json from `T2_TEXTCNN_MODEL_PATH` (default: corpus/models/t2_textcnn)
   - Pure PyTorch, no transformers dependency
   - Lazy loading with fallback to passthrough mode
   - Singleton accessor `get_detector()`

2. **Server integration**: Update `detection/server.py`
   - Add `detect_t2_textcnn()` method that runs per TextPart
   - Register detector version "textcnn-1.0.0"
   - Add `t2_textcnn` to `DetectorStatus` list with covered_classes (same as classifier)
   - Respect `T2_BACKEND` env var (default: textcnn when model exists)

3. **Docker bundling**: Update `Dockerfile.detection`
   - Copy F_distill artifacts to `/models/t2_textcnn/`
   - Model path in container: `/models/t2_textcnn/`

4. **Environment configuration**:
   ```bash
   # Optional: use alternative model path
   export T2_TEXTCNN_MODEL_PATH=/custom/path

   # Optional: disable TextCNN (fallback to distilbert/off)
   export T2_BACKEND=off

   # Optional: adjust confidence threshold
   export T2_TEXTCNN_THRESHOLD=0.60  # default
   ```

5. **API key security** (optional hardening):
   - Add `SAIGA_API_KEY` env var to `detection/server.py`
   - Enforce `Authorization: Bearer <key>` in /detect request header
   - If key is missing, reject with 401 (can be disabled by omitting env var)

## Alternatives
- **Use DistilBERT classifier instead**: Rejected — too slow (p95 ~ 3ms) and too large (420MB), exceeds 4 vCPU budget
- **Use GLiNER NER**: Rejected — same reasons as DistilBERT
- **Drop T2 tier entirely**: Rejected — T1 regex is insufficient for grey-zone texts (ADR-009 Task 1 results)
- **Run TextCNN in separate container**: Rejected — adds operational complexity; single container is simpler for 4 vCPU budget
- **Add API key middleware**: Could be added later; keeping it optional for now to minimize friction

## Consequences
**Positive:**
- TextCNN is now the fastest T2 detector (0.3ms p95) and smallest (6.3MB)
- No transformers dependency reduces startup time and memory footprint
- Fails closed on missing model (passthrough mode, no findings)
- Easy to disable via T2_BACKEND for A/B testing or fallback scenarios
- Go backend can fingerprint detector capabilities from DetectorStatus

**Negative:**
- TextCNN is a shallow model (3 convolution kernels) vs DistilBERT's deep encoder; may miss nuanced patterns
- Vocabulary is limited to 14,791 tokens from the corpus; rare tokens are mapped to UNK (ID=1)
- Confidence threshold (0.60) is higher than classifier (0.55); may miss some true positives
- No session history context (unlike GLiNER's history parameter); each message is processed independently

**Migration:**
- Existing /detect clients continue to work without changes (backward compatible)
- DetectorStatus gains a new entry; Go backend must handle it (already structured, no schema change)
- Go backend integration (ADR-011) adds SAIGA detection stages p3b_saiga_detect and q7_saiga_leakage
- SAIGA weights aligned with dlp.go scale (credentials→ScoreMax, trade_secrets→5000, PII→4000/1500, source_code→1500, export_controlled→1000)
- SAIGA RuleID format: `saiga.leakage.<data_class>`

**Revisit when:**
- A new corpus revision lands — re-evaluate TextCNN performance vs other candidates
- A new layer-2 candidate is proposed — compare against updated harness
- Deployment budget changes (GPU tier, more vCPU) — TextCNN may no longer be optimal
- Corpus drift is observed — TextCNN may need fine-tuning or threshold adjustment
- T3 LLM judge integration (ADR-011) — full SAIGA stack deployment
