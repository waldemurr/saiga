# Decisions — AI Protection Core

Status: authoritative. Supersedes ad-hoc discussion notes.
Owner: project owner (human). Changes require an explicit "accepted" entry here.
Related: `quality-ledger.yaml` (machine-validated queue), `docs/adr/` (per-decision ADRs),
`docs/adr-open-questions.md` (unresolved items).

Format per decision:
- ID, title, status (accepted | deferred | open), date, review date (if any)
- Decision (one paragraph, imperative)
- Rationale (why; what it prevents)
- Consequences (what becomes possible/impossible)
- Supersedes / superseded by (cross-refs)

---

## A1 — MVP Core boundary
- Status: accepted. Date: 2026-11-26. Review: on Phase 1 exit.
- Decision: v1 Core includes OpenAI-compatible gateway, T1 detectors,
  Presidio + custom recognizers, pseudonymization + vault, audit mode,
  per-key policy, contracts, minimal event sink, minimal UI.
  v1 Core excludes endpoint agent, browser extension, fingerprint index,
  local LLM judge, TLS interception.
- Rationale: prevents scope creep; 2-person team; ready-for-pilot deliverable.
- Consequences: Core consumes Platform 1 and Platform 2 through contracts;
  excluded items are revisited only via a new decision.
- Supersedes: none.

## A2 — Language split is deferred, not preemptive
- Status: accepted. Date: 2026-11-26. Review: when trigger fires.
- Decision: single deployment until a trigger fires. Triggers: (a) p95 added
  latency outside budget on production load, (b) gateway scaling blocked by
  the detection process, (c) GPU pool needed separately from CPU gateway.
  Contracts must allow split without rewrite.
- Rationale: 2-person team should not pay infra tax before evidence.
- Consequences: gateway and detection share a deployment in v1;
  contract boundaries are the only guarantee of future split.
- Supersedes: none.

## A3 — Vault: separate service, session-scoped, policy-defined restore
- Status: accepted. Date: 2026-11-26. Review: after Phase 1 pilot.
- Decision: vault is a separate service, encrypted at rest, per-session key,
  TTL. Session = conversation with history. Hosting options (all valid,
  chosen at deployment): machine memory / on-prem company API / hosted by us.
  Scalability designed in from day one. Restore behavior on unrecoverable
  placeholder is company/team/sprint policy (warn | block | pass-with-marker),
  not hardcoded. Self-generated placeholder protection: working tokens in
  the style of LLM tags + vault-membership check on restore.
- Rationale: prevents hardcoded security posture; supports per-team policy;
  keeps useful LLM answers without silently leaking.
- Consequences: contracts include VaultEntry and Session; gateway must
  consult vault on every restore; policy is data, not code.
- Supersedes: "restore or fail-closed" as a fixed contract.

## A4 — Fail-mode default
- Status: accepted. Date: 2026-11-26. Review: 2027-03-01.
- Decision: v1 default — block for known high-risk classes; report to
  security + warning for low-risk/unknown (fail-open with
  `detector_unavailable` event). Fixed by flag with a review date.
- Rationale: blocks the costly error (leak of high-risk data) while not
  bricking UX on detector outages for low-risk traffic.
- Consequences: every detection decision records which fail-mode applied;
  security team must be able to see `detector_unavailable` events.
- Supersedes: none.

## A5 — Contracts are relations-friendly and evidence-minimal
- Status: accepted. Date: 2026-11-26. Review: with contracts v0 review.
- Decision: `reason`, `redactions`, `rules` are separate entities for a
  relations-based DB; access by key, not index scan. `evidence_ref` and
  `detector_version` are mandatory. Schemas are versioned and extensible.
  `Event` carries no raw text by default.
- Rationale: enables fast queries and evidence minimization; supports
  future UI and analytics without schema rewrites.
- Consequences: contracts v0 must be reviewed as a set; migrations are
  forward-only.
- Supersedes: none.

## A6 — Identity in v1
- Status: accepted. Date: 2026-11-26. Review: when first integration needs IdP.
- Decision: v1 uses API keys in the gateway (per-key policy).
  IdP integration is a later adapter, not a v1 dependency.
- Rationale: unblocks Phase 1 without OIDC complexity.
- Consequences: per-key policy is the unit of authorization in v1.
- Supersedes: none.

## B1 — External models are allowed; guard is ours
- Status: accepted. Date: 2026-11-26.
- Decision: external models are the primary use case; our guard is the
  protection layer. Strict prohibition is an anti-pattern.
  Shadow-AI discovery and total control belong to Platform 2 and network
  policy, not to Core.
- Rationale: prohibition pushes users to bypass; protection-with-allowed-
  service is the product.
- Consequences: Core is inline prevention; Platform 2 owns discovery.
- Supersedes: none.

## B2 — Multisystem, Linux first
- Status: accepted. Date: 2026-11-26.
- Decision: Linux first; Windows iteratively via the same contracts;
  reuse where possible. Practicality over completeness.
- Rationale: 2-person team; contract-driven ports.
- Consequences: endpoint work (Platform 2) inherits this order.
- Supersedes: none.

## B3 — Providers in scope
- Status: accepted. Date: 2026-11-26.
- Decision: Anthropic, GPT, Gemini, Kimi, and other Chinese providers are
  allowed through our layer. Internal company solutions are out of scope;
  the company decides there.
- Rationale: protect the company from leaks, not police internal tools.
- Consequences: gateway adapters cover these providers; out-of-scope tools
  are the company's responsibility.
- Supersedes: none.

## B4 — Confidentiality labels are owned by the company
- Status: accepted. Date: 2026-11-26.
- Decision: the company defines the protected-data list and applies
  confidentiality labels; Core accepts labels and applies policy. Core
  does not restrict what the company may label.
- Rationale: trade secret definition is a business decision.
- Consequences: label taxonomy owner is the company, not Core.
- Supersedes: none.

## B5 — Minimal UI in Core
- Status: accepted. Date: 2026-11-26.
- Decision: Core ships a minimal UI (detections, audit, policy switches,
  kill switch, override queue). MVP is a standalone ready-for-pilot
  solution. UI may be absorbed by an integration later; this is expected.
- Rationale: demoable artifact; integration-ready, not integration-bound.
- Consequences: UI scope is bounded; no designer dependency in v1.
- Supersedes: none.

## B6 — Team
- Status: accepted. Date: 2026-11-26.
- Decision: 2 people, AI-powered (Claude + GLM). Timeline estimates assume
  this.
- Rationale: reality constraint.
- Consequences: scope decisions that assume larger teams are rejected.
- Supersedes: none.

## B7 — Home machines are out of scope
- Status: accepted. Date: 2026-11-26.
- Decision: home machines are outside scope. Work machines are company
  property; we install software. A VM on the company network with
  user-brought API keys counts as a work machine. Work/personal separation
  is strict.
- Rationale: company has no authority on personal devices.
- Consequences: endpoint (Platform 2) only targets company-managed devices.
- Supersedes: none.

## B8 — Corpus is synthetic + open sources
- Status: accepted. Date: 2026-11-26.
- Decision: corpus is synthetic plus open sources; richness matters more
  than "realness". Populated by expert subagents. For English, use
  existing resources.
- Rationale: no public RU industrial benchmark exists; build our own.
- Consequences: corpus quality is an explicit deliverable (C1).
- Supersedes: none.

## C1 — Corpus is a versioned artifact with a CI gate
- Status: accepted. Date: 2026-11-26.
- Decision: corpus is a separate versioned artifact with a CI gate.
  Phase 1 does not close without a corpus v0 run.
- Rationale: measurable exit criteria.
- Consequences: CI fails on recall regression for critical classes.
- Supersedes: none.

## C2 — Latency budgets are explicit
- Status: accepted. Date: 2026-11-26.
- Decision: budgets for 1KB and 10KB are separate; set from behavioural
  analysis; user comfort matters, security takes priority.
- Rationale: one number hides the real distribution.
- Consequences: detection tiers have per-size targets; exceeding them
  triggers fail-mode.
- Supersedes: none.

## C3 — Streaming: no mid-stream block in pilot
- Status: accepted. Date: 2026-11-26.
- Decision: request scanned fully before forwarding; response buffered,
  no mid-stream block in the pilot. Leave room for a more complex
  architecture.
- Rationale: pilot UX and simplicity.
- Consequences: response-side leaks are caught post-hoc in pilot;
  revisited after pilot.
- Supersedes: none.

## C4 — Fingerprint index is deferred
- Status: accepted. Date: 2026-11-26. Review: after pilot.
- Decision: fingerprint evaluation happens after the pilot; the decision
  forks on secret-corpus size. Algorithm choice (shingled/LSH/simhash)
  is a Phase 3 design task.
- Rationale: index design depends on real corpus; guessing now wastes
  effort.
- Consequences: v1 relies on T1 EDM for known identifiers; fingerprint
  is a Phase 3 concern.
- Supersedes: none.

## C5 — Graceful degradation and signed control plane
- Status: accepted. Date: 2026-11-26.
- Decision: graceful degradation down to restricting access to third-party
  agents; sign commands, policies, updates.
- Rationale: offline agent + internet is a real failure mode; unsigned
  control is an attack surface.
- Consequences: kill-switch and policy delivery are signed and verified.
- Supersedes: none.

## C6 — Phase order with explicit gates
- Status: accepted. Date: 2026-11-26.
- Decision: Phase 0a (contracts) → 0b (corpus v0 in parallel with Phase 1)
  → Phase 1 closes only with corpus v0 run.
- Rationale: contracts unblock others; corpus prevents false "done".
- Consequences: Phase 1 exit criteria are measurable.
- Supersedes: none.

## D1 — RU spike before pseudonymization
- Status: accepted. Date: 2026-11-26. Review: after spike.
- Decision: spike Presidio + GLiNER on Russian before building
  pseudonymization. Plan B: fine-tune XLM-R.
- Rationale: no public benchmark for RU industrial text; validate early.
- Consequences: Phase 1 schedule includes a spike checkpoint.
- Supersedes: none.

## D2 — Security over answer quality
- Status: accepted. Date: 2026-11-26. Open sub-item: selective pseudonyms.
- Decision: security over quality. Keep A/B. Selective pseudonyms conflict
  with security policy — open question. Acceptable alternative to evaluate:
  full rephrasing of entities with reversibility assessment.
- Rationale: leaks are the costly error; quality is a trade-off.
- Consequences: pseudonymization is default-on; quality regressions are
  accepted within budget.
- Supersedes: none.

## D3 — Security engineer has admin access on company machines
- Status: accepted. Date: 2026-11-26.
- Decision: security engineer on a company machine has admin access and
  everything needed. Home machines are out of scope. A VM on the company
  network is a work machine.
- Rationale: investigation requires context; separation is strict.
- Consequences: break-glass is role-based on managed devices only.
- Supersedes: none.

## D4 — Boundary: Core is inline prevention; DLP is discovery
- Status: accepted. Date: 2026-11-26.
- Decision: Core = inline prevention; Platform 2 (DLP) = discovery +
  network policy. Boundaries are explicit in `docs/architecture-v0.md`.
- Rationale: prevents overlap and duplicated effort.
- Consequences: features must be assigned to one side before design.
- Supersedes: none.

## D5 — Multilingualism is late; near-abroad first
- Status: accepted. Date: 2026-11-26.
- Decision: multilingualism is not in early phases. Priority is
  near-abroad languages (Kazakh, Kyrgyz, etc.) on customer request.
- Rationale: demand-driven language rollout.
- Consequences: RU + EN in early phases; other languages via corpus
  additions (C1).
- Supersedes: none.

## D6 — Local model is company-hosted and company-secured
- Status: accepted. Date: 2026-11-26.
- Decision: local model for Restricted runs on company infrastructure;
  the company secures it. User-hosted models are treated as third-party
  APIs and are outside our control.
- Rationale: infrastructure ownership is the company's; our layer routes,
  it does not host.
- Consequences: gateway routes by label; model security is not Core scope.
- Supersedes: none.

## E1–E5 — First week
- Status: accepted. Date: 2026-11-26.
- Decision: first week delivers contracts v0, ADRs A1–A6, corpus v0,
  Presidio+GLiNER RU spike, fail-mode flag in gateway config.
- Rationale: unblocks everything else.
- Consequences: Phase 1 start depends on these five artifacts.
- Supersedes: none.