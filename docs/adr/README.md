# Architecture Decision Records

| ADR | Decision | Status | Review by | Trigger-based revisit |
|---|---|---|---|---|
| [001](ADR-001-mvp-core-scope.md) | A1 MVP Core scope | Accepted | 2027-02-26 | Pilot gate |
| [002](ADR-002-single-deployment-split-ready.md) | A2 Single deployment, split-ready | Accepted | 2027-03-15 | p95 / scaling / GPU triggers |
| [003](ADR-003-vault-service.md) | A3 Vault as separate service | Accepted | 2027-02-12 | Hosting chosen / unrecoverable-rate |
| [004](ADR-004-fail-mode-v1.md) | A4 Fail-mode v1 | Accepted (flagged) | 2027-01-29 | Flag expiry |
| [005](ADR-005-contracts-principles.md) | A5 Contracts principles | Accepted | 2027-02-26 | v1 freeze |
| [006](ADR-006-api-keys-v1.md) | A6 API keys in gateway | Accepted | 2027-05-31 | First IdP customer |
| [007](ADR-007-corpus-decontamination-v101.md) | Corpus decontamination & revision strategy (v1.0.1) | Accepted | 2027-03-08 | Label-coercion hypothesis / new corpus revision / new external benchmark |
| [008](ADR-008-label-consistency-v102.md) | Label-coercion resolution & kind/label consistency gate (v1.0.2) | Accepted | 2027-03-08 | Next corpus revision / hard-negative pool feedback / recipe-label change |
| [009](ADR-009-layer-2-comparison-harness.md) | Layer-2 comparison harness: holdout contract, fairness rules, CPU perf protocol | Accepted | 2027-03-08 | Production T2 fine-tune starts / new corpus revision / new layer-2 candidate / deployment budget changes |
| [010](ADR-010-textcnn-deployment.md) | TextCNN detector deployment (ADR-009/Task 6) | Proposed | 2026-12-11 | Next corpus revision / TextCNN performance drift / new layer-2 candidate |

Review dates are proposals computed from the week-1 start (2026-11-30); confirm them against the phase plan. Dates, not phases, are used so that a missed phase does not silently postpone a review.
Format: Context, Decision, Alternatives, Consequences, Revisit when. Open questions live in `docs/adr-open-questions.md`, not here.
Source research: "Secure AI Gateway & Security Workspace" (26 Nov 2026), cited by section number.
