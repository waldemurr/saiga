# ADR-001: MVP Core scope (A1)
Status: Accepted, 2026-11-26. Review by: 2027-02-26 (pilot gate).

## Context
Two engineers, AI-assisted. Goal is a ready-for-pilot guard in front of external LLM APIs, not a DLP platform (decisions B1, D4). Research doc section 8 sketched a six-phase plan covering endpoint, labels and AI classifiers; that is Platform 2 plus later work.

## Decision
MVP Core contains: OpenAI-compatible gateway; T1 detectors; Presidio with custom recognizers; pseudonymization with vault (ADR-003); audit mode; per-key policy; contracts v0; minimal event sink; minimal UI (docs/ui-minimal.md).
Not in MVP: endpoint agent, browser extension, fingerprint index, local LLM judge, TLS interception.

## Alternatives
- Include the browser extension: covers web chat UIs, but that is discovery and endpoint territory (D4) and doubles the surface. Rejected for v1.
- Include a local judge for the grey zone: needs GPU and corpus maturity first (research 4.5). Deferred.
- Gateway only, no UI: faster, but the pilot would need a security-engineer view to tune audit mode. Rejected (B5).

## Consequences
- Coverage is API/gateway traffic only; people who paste into web chats are outside Core and handled by Platform 2 plus network policy (D4).
- Audit-first rollout: nothing is enforced until the corpus gate (C1) and pilot data justify it.
- Every deferred item needs an explicit entry with a review date in docs/mvp-scope.md.

## Revisit when
Pilot gate; or a pilot customer cannot adopt without one of the excluded items AND it cannot be provided by Platform 2.
