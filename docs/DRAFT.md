# Secure AI Gateway & Security Workspace

*Research, validation of ideas, master plan, integration points and technical recommendations. Prepared 26 Nov 2026.*

## 1. Executive summary

**Goal.** Let a manufacturing/development company use external LLM APIs (Claude, GPT, Gemini) without leaking personal data, credentials, source code or trade secrets, and give security engineers a workspace to observe, tune and control that protection.

**Core conclusion.** Your five ideas are not alternatives; they are layers of one pipeline with different cost and latency. Big vendors converge on the same shape: *classify and label data at rest, inspect at the egress point (endpoint, browser, proxy/gateway), apply graded actions (audit, warn, block with override, block), and feed an investigation console.* The most defensible thing to build is **a self-hosted LLM gateway with a tiered detection engine**, plus an **endpoint/browser sensor** for the paths that bypass the gateway.

| # | Idea | Verdict | Role in the system |
| --- | --- | --- | --- |
| 1 | Static analysis (clipboard, files, network) | **Valid, but split it.** Do not start with TLS interception | Tier 1 detection (regex, checksums, secrets, fingerprints) running in agent, extension and gateway |
| 2 | NER gateway | **Strongest idea; build first** | Tier 2: multilingual NER plus custom recognizers, reversible pseudonymization |
| 3 | Multiclass guards (HF) | **Valid, but redefine.** Off-the-shelf guards are safety/injection tools, not DLP tools | Train your own multi-label *data-class* classifier; use Prompt Guard-type models only for inbound/RAG/agent content |
| 4 | Document marking + watchers | **High value, highest effort.** Labels alone cannot stop copying | Labels + content fingerprints + endpoint watcher; deterrence and traceability, not absolute prevention |
| 5 | LLM judges | **Use as tier 3 and offline analytics**, not as the default inline check | Local judge for ambiguous cases, analyst copilot, regression testing of rules |

**Integration verdict.**

- **Knowledge & Work-Process Platform (README 1):** high realizability. It is both the first *protected workload* (its generation adapters call OpenAI-compatible and external APIs) and a good home for approvals, exceptions and the workflow engine. Its Postgres-as-security-boundary design maps directly to classification-aware retrieval.
- **DLP/EDR Platform (README 2):** high realizability for sensors, telemetry and UI. It already has the agent modules, policy versioning, command channel, Kafka pipeline and realtime UI that this project needs. Its current content checks (substring keywords) are the part to replace.

**Recommended shape:** a third, small codebase, the *AI Protection Core* (gateway + detection service + policy engine), with shared contracts that both existing projects consume. Do not merge the two projects into each other.

## 2. Threat model

**Leak channels (ordered by how often they happen in practice).**

1. Copy-paste of text into a browser chat UI (no file left behind to scan).
2. File uploads to chat UIs.
3. Developer tooling: IDE plugins, CLI agents, scripts calling provider APIs with source code and secrets.
4. Personal accounts and personal devices, browser extensions with broad page-read permissions.
5. Your own AI apps (RAG, assistants) sending retrieved internal documents to an external model.
6. Model output carrying sensitive data, and prompt injection via retrieved documents.

**Data classes.** (a) personal data (names, national IDs, contacts, HR, medical); (b) credentials and keys; (c) source code and configs; (d) trade secrets: drawings, BOMs, formulations, process parameters, pricing, supplier terms, project codenames; (e) customer/partner confidential data; (f) export-controlled or contractually restricted data.

**Adversaries.** Careless employee (majority), shadow-AI adopter, malicious insider (deliberate evasion), external attacker using prompt injection. Design for the first two; make the third *detectable and attributable*, not impossible.

**Honest limit.** No software control stops a photographed screen or retyped content. The achievable goals are: prevent accidents at scale, make deliberate exfiltration costly and traceable, and keep an evidence trail.

## 3. What big tech and vendors actually do

**Microsoft Purview.** Endpoint DLP can block paste and upload to AI sites on managed devices, with rules built on sensitive information types or sensitivity labels, and Microsoft recommends running in simulation mode first. Edge adds in-browser inspection of prompts typed or pasted into consumer AI apps. Labels with encryption are positioned as one of the strongest protections because third-party AI apps cannot process encrypted content. Copilot itself respects labels and permissions. Rollout pattern worth copying: audit everywhere, then "block with override" for approved tools, then hard block for consumer AI. Practitioners report real friction: paste rules only match when the AI-site group is attached directly to the rule, silent "block" for paste enforces less reliably than "block with override", and one community answer cites roughly 85% detection efficacy for non-Microsoft AI sites (informal, not an official figure).

**Google Model Armor + Sensitive Data Protection.** A screening service for prompts and responses covering injection/jailbreak, harmful content, malicious URLs, PDF text and sensitive data, with separate templates for input and output, tunable confidence thresholds, and de-identification through Sensitive Data Protection. Lessons: Google recommends *separate input and output templates*, iterative threshold tuning against known-good and known-bad corpora, and user feedback on false positives. Basic sensitive-data mode covers few types (mainly US-oriented); the advanced template is needed for real coverage. The injection and safety filters are documented as tested on a language list that does not include Russian, so verify before relying on them for Russian text.

**AWS Bedrock Guardrails.** Managed content filters, denied topics and PII handling in front of models; compared in academic work alongside Llama Guard, Llama Firewall, NeMo and Prompt Guard as architectures that sit on the LLM data path.

**SASE/SWG vendors (Cloudflare, Zscaler, Netskope, others).** Inline prompt DLP through TLS inspection or direct AI-proxy endpoints, shadow-AI discovery, tenant restrictions (personal vs corporate account), browser isolation. Structural limits: gateways only control traffic routed through them; browser sessions need inspection or an agent; certificate-pinned thick clients are hard to inspect; semantic detection is often an add-on SKU. Zscaler reports very large DLP violation volumes tied to ChatGPT in 2025, so alert fatigue is a design problem, not an edge case.

**Open source building blocks.**

- *Microsoft Presidio:* de-facto standard PII framework (recognizers, anonymizers, custom recognizers).
- *GLiNER family:* zero-shot, label-conditioned NER; GLiNER2-PII (0.3B, 42 PII types, multilingual, synthetic training data) is a recent example. Its headline results come from its own authors on one benchmark, so validate on your data.
- *Llama Guard 4 (12B), Prompt Guard 2 (86M), NeMo Guardrails, Guardrails AI:* safety and injection tooling. A 2026 benchmark of 14 open guard models found size does not predict performance and that large models can be very conservative (missing up to \~75% of unsafe content), so test recall yourself.

**Take-aways.** (1) Everyone uses tiers and graded actions. (2) Everyone ships an activity explorer and a simulation/audit mode. (3) Language coverage and local identifiers are the usual weak spot, which is your differentiator. (4) Pure inline LLM judging is rare; vendors use classifiers inline and LLMs for analysis.

## 4. Validation of each idea

### 4.1 Static analysis of clipboard, files and network traffic

**Split into three sensors:**

- *Clipboard/paste:* needs an endpoint agent or browser extension. The *destination* (which site/app) matters as much as the content. Expect OS-specific work.
- *Files:* file-system watchers plus scan-on-write/scan-on-upload. Cheap and reliable for local paths; combine with labels (4.4).
- *Network:* **TLS interception** (local or cloud proxy) gives broad coverage but brings certificate management, pinned-app breakage, privacy/legal exposure and constant maintenance. An **explicit gateway** (apps and developers point at your OpenAI/Anthropic/Gemini-compatible endpoint) is simple and precise for API traffic. Recommendation: *gateway for API traffic + browser extension for web chat UIs + DNS/egress allow-lists to push people toward the gateway*; defer TLS interception.

**Tier 1 detectors (microseconds to milliseconds):** regex with validators (checksum IDs, Luhn, IBAN), secret scanners (key formats plus entropy), source-code detectors, file-type checks, **exact-data matching** (hashed lists of known customer IDs, part numbers, codenames) and **document fingerprints** (shingled hashes/simhash to recognise excerpts of protected documents).

**Verdict:** essential, cheap, deterministic, explainable. Weakness: misses paraphrase and context, so it feeds tier 2.

### 4.2 NER gateway

**Design.** A proxy with an OpenAI-style API (plus adapters for Anthropic and Gemini formats) that parses messages and tool payloads, runs detectors, applies a policy action, forwards a sanitized request, then processes the response (output scan and *re-hydration* of pseudonyms so users see real values).

**Model choice.**

- Start with **Presidio as the orchestration layer** plus custom recognizers for local identifiers and your own entities.
- Add a **zero-shot multilingual NER (GLiNER-class)** for names, organizations, locations and *custom labels* such as "internal project codename", "supplier", "part number". Zero-shot labels let security engineers add classes without retraining.
- Fine-tune a BERT/XLM-R-class encoder on your own labelled data once you have it. This is where recall on domain entities (equipment, drawings, process terms) is won.
- Run on CPU via ONNX first; most traffic is short text. Measure before buying GPUs.

**Key design choice: reversible pseudonymization.** Replace a real name with `PERSON_7`, keep the mapping in a per-session vault, restore it in the response. LLM answers stay useful, which is what stops users from bypassing the control.

**Pitfalls.** NER is context-sensitive and weaker on noisy or multilingual text; it never reaches 100% recall, so it needs tier 1 and policy-level fallbacks. Entities split across messages need *session-level accumulation*. Code, tables and logs need format-aware parsing. Encoded or obfuscated content (base64, transliteration, homoglyphs, split strings) must be normalised first.

**Verdict:** build first. Highest value per engineering week.

### 4.3 Multiclass guards

Three different things share the word "guard":

1. **Safety guards** (Llama Guard, ShieldGemma, Qwen Guard): harmful-content taxonomies. Mostly irrelevant to leakage.
2. **Injection guards** (Prompt Guard 2, Prompt Shields): relevant to your RAG and agent flows, where retrieved documents can attack the model. Small and fast.
3. **Data-class classifiers** (what you actually need): multi-label "what kind of company data is this text": source code, drawings/CAD metadata, HR, finance, customer data, credentials, supplier terms, export-controlled, public.

**Recommendation.** Train (3) yourself: a small multilingual encoder, multi-label head, calibrated thresholds per class, trained on your documents plus synthetic data (LLM-generated, then human-reviewed). Use it as tier 2b alongside NER. Use (2) only on inbound content. Treat (1) as optional.

**Pitfall.** Do not pick by parameter count or leaderboard; build a **small internal evaluation set per class and language** and track recall (misses are the costly error) and false positives per 1,000 requests.

**Verdict:** valuable once you have labelled data; the natural consumer of the documents that idea 4 labels.

### 4.4 Document marking and watchers

**What big tech does.** Sensitivity labels apply encryption, visual markings (headers, footers, watermarks) and travel with the file; DLP rules can use the label as a condition; third-party apps can read labels through an SDK. The label is metadata, so it is lost when text is copied out of the document.

**What to build (in this order).**

1. **Label model:** small taxonomy (Public / Internal / Confidential / Restricted) and a source of truth (file metadata, DMS/ERP/PLM attribute, folder rule, or your KB platform scope).
2. **Label ingestion** from existing systems instead of a new labelling UX. A label nobody sets is worthless, so auto-label by rules and classifier (4.3) and let owners correct.
3. **Fingerprint index** of every labelled document (shingled hashes at paragraph and sentence level). This survives copy-paste: the detector recognises *content*, not the label.
4. **Visible + invisible marking** on exports and prints: footer or watermark with user ID/date; optional invisible per-recipient variants for leak attribution. Deterrence and forensics only; text watermarks are removable.
5. **Watcher** on managed endpoints: file-system events on labelled files (open, copy, archive, upload, print, move to removable media), reporting to the sensor, blocking per policy, using the same detector contract as everything else.
6. **Honeytokens/canaries:** fake credentials and records in sensitive repos and documents; any appearance in a prompt or egress log is a high-confidence alert.

**Limits to state clearly.** Preventing copying works only on managed endpoints with an agent. Screenshots, photos and retyping defeat it. OCR is needed for images and scanned PDFs. Encryption-based protection (OS or office-suite rights management) is the only strong preventive control, so integrate with it where it exists rather than rebuilding it.

**Verdict:** high value for trade secrets, the largest effort; run as its own phase.

### 4.5 LLM judges

- **Where they win:** ambiguous, context-dependent cases ("is this paragraph a confidential process description or a textbook one?"), classifying documents, explaining a decision to the analyst, drafting rules, red-teaming your detectors.
- **Where they lose:** inline latency and cost. Vendor material cites seconds for large-model judges versus tens to \~150 ms for small specialised judges (indicative only). Judges can be prompt-injected by the very text they judge, and a cloud-hosted judge is itself a leak path.
- **Design rules:** (1) judge runs **locally** (self-hosted 7B-30B class) on data that is already redacted or fingerprint-matched; (2) invoked only for the "grey zone" of tier 1/2 scores; (3) structured output (label, confidence, evidence span IDs, no free text); (4) never overrides a deterministic block; (5) also used asynchronously for review queues and for continuously evaluating tier 1/2 on sampled traffic. One recent preprint reports \~95% category accuracy for a fine-tuned local 27B document classifier; promising but single-source, so replicate on your data.

**Verdict:** tier 3 plus analytics. Becomes cost-effective inline only after distillation into a small model once criteria are stable.

## 5. Security engineer's workspace

### 5.1 Dashboards

Purview's activity explorer and vendor consoles set the baseline. Minimum useful views:

- **Posture:** AI destinations seen (sanctioned/unsanctioned/personal account), volume by department, share of traffic through the gateway vs. bypass.
- **Detections:** findings by data class, rule, action, destination; trend; top groups by *risk score* (individuals only on demand).
- **Quality:** false-positive rate, override rate and reasons, detector latency (p50/p95/p99), recall estimates from sampled audits.
- **Cost/usage:** tokens and spend per team and model (the gateway gives this for free).
- **Incident queue:** grouped findings into cases, with assignment and SLA.
- **LLM analyst panel:** natural-language questions over events, case summaries, "why was this blocked", draft rule suggestions. The copilot sees **metadata and redacted snippets only**, runs on a local model, and every answer cites event IDs.

### 5.2 Native control panel with off-switches

Think of it as a safety console, not a settings page.

- **Granular switches:** per channel (clipboard, file, browser, gateway), per destination (domain/provider/model), per data class, per group/user, per device ring.
- **Action ladder per rule:** off, audit, warn, block with override (reason required), block.
- **Emergency controls:** per-channel fail-open/fail-closed defaults (fail-closed for Restricted data, fail-open with alert for low-risk), a **kill switch** that returns agents to audit-only within seconds, and **break-glass** access with dual approval, time limit and full audit.
- **Safety of the switches:** every change is versioned, attributable and reversible; global switches require a second approver.
- **Agent tamper protection:** signed policies, signed agent updates, heartbeat alarms when an endpoint stops reporting.

### 5.3 Agile management interface and infrastructure-as-code

Yes, and this is where you can beat most vendors. **Policy-as-code:**

- Policies, label taxonomy, destination lists and detector settings as versioned files (YAML plus an expression language such as CEL, or Rego) in Git.
- Pull request, then CI runs the **evaluation corpus** (must-block and must-allow examples) and an impact diff, then review, then deploy through **rings** (canary group, department, all) with automatic rollback on error or override-rate spikes.
- The UI is a *view and editor over the same repository* (edits create PRs), so engineers and non-engineers share one source of truth.
- Expose a small API (or Terraform-provider-style interface) for destinations, groups and rule sets. Both of your projects already have the pattern: versioned workflow files loaded by a CLI (Project 1) and policy versioning with rollback (Project 2).
- Exception handling as a workflow: request, approver, time-boxed exception, auto-expiry, all audited.

## 6. Reference architecture

```
 Users / Devs / Apps
   |         |            |
 Browser   Endpoint      App & CLI traffic
 extension  agent             |
   |         |                v
   |         |        +--------------+
   +----+----+        |  LLM Gateway |  (OpenAI/Anthropic/Gemini-compatible,
        |             |  + adapters  |   streaming, per-key routing)
        v             +------+-------+
 +--------------------------------------+
 | Detection service (gRPC/HTTP)        |
 | T1 regex/secrets/EDM/fingerprint     |
 | T2 NER + data-class classifier       |
 | T3 local LLM judge (grey zone only)  |
 +--------------+-----------------------+
                | Decision {allow|redact|warn|block, findings, latency}
   +------------+-----------+
   Policy engine (Git, rings) | Event bus -> evidence store -> Workspace UI
   Label & fingerprint index  | (findings hold spans/hashes, not raw text)
                              v
              External LLMs   |   Local LLM (Restricted data)
```

**Key contracts (define first, in protobuf/JSON Schema):** `Finding` (class, span, confidence, detector, version), `Decision` (action, reasons, redactions, latency, fail mode), `Label` (level, source, document ID, fingerprint refs), `Policy` (version, rules, rollout ring), `Event` (actor, channel, destination, decision).

**Routing by label (powerful and cheap):** Public/Internal go to an external API after redaction; Confidential goes only to approved providers with zero-retention terms and pseudonymization; Restricted goes to a **local model only** or is blocked.

**Fail behaviour.** Detector timeout budget (starting targets: tier 1 under 20 ms, tier 2 under 150 ms), then apply the per-class fail mode. Never let the detection service be a silent single point of failure.

**Evidence privacy.** Store spans, hashes and redacted context; raw content only under a break-glass, time-limited flag. This mirrors your Project 1 rule that admin/auditor roles have no content access.

## 7. Integration with your projects

### 7.1 Knowledge & Work-Process Platform (README 1)

**Realizability: high.** What lines up:

| This project needs | Already in Platform 1 | Work required |
| --- | --- | --- |
| Protect an LLM consumer | Provider adapters (fake, OpenAI-compatible: Ollama, vLLM, approved external APIs) | Point the OpenAI-compatible adapter at the gateway; Anthropic/Gemini adapters live on the gateway side. Small |
| Label-aware data flow | Scoped tables with forced RLS, `binding_rule`, approver role, retrieval service | Map scope/binding to label levels; filter retrieval *before* generation; route Restricted chunks to the local model profile (`--profile ollama`). Medium |
| Async jobs (async judge, fingerprinting) | Outbox worker (ingestion, notifications, sweeps) | New job types; fingerprint on ingest. Small |
| Exceptions, approvals, policy-change requests | Workflow engine (process 34.01, versioned YAML, audited DB functions) | New workflow definitions ("AI exception request", "policy change"). Small-medium |
| Workspace UI | React + Mantine SPA, OpenAPI-generated types, admin KPI page | New security pages; reuse auth, notifications, audit. Medium |
| Audit/ops | Audit log, backups, restore rehearsal, rate limits | Reuse as is |
| Output/citation checking | Answer pipeline with citation validation | Add an output DLP scan step |

**Fit with its security model.** Postgres as the boundary and a separate login role per code path means detection/evidence tables can be another role-scoped schema (for example a dedicated login role for the gateway's event sink), with SECURITY DEFINER functions for admin mutations. The existing rule that `admin`/`auditor` have no content access should become the rule for the security workspace: engineers see findings and metadata by default.

**Gaps and risks.** Python is fine for the control plane and for a CPU ONNX detector, but keep the *data-plane gateway* a separate service so it does not inherit the app's deploy cycle. The synthetic Russian demo corpus is a ready seed for evaluation sets. Do not store raw prompts in the same tables as documents.

**Best first use:** make Platform 1 the **reference customer** of the gateway (Phase 1) and the **home of approvals and label ownership**.

### 7.2 DLP/EDR Platform (README 2)

**Realizability: high for sensors, telemetry and UI; moderate for inline prevention.**

| This project needs | Already in Platform 2 | Work required |
| --- | --- | --- |
| Endpoint sensor | Agent modules: file control (watch paths, forbidden-content check, `.blocked` rename), user activity (clipboard, keywords), print control, software control | Replace substring keyword checks with calls to the Detection service (tier 1 locally in the agent, tier 2 over gRPC with a strict timeout). Add AI-destination awareness |
| Browser/web-chat coverage | Web control reads browser history (after the fact) | **Gap:** history is not inline. Add a browser extension (paste/upload/prompt hooks) or route through the gateway; keep history scan for discovery |
| Policy distribution | Policy CRUD, versioning, assignment, current+previous, rollback | Extend the policy schema with channel/destination/data-class/action ladder; add rings |
| Remote kill switch / actions | Command service (LockUSB, BlockFile, KillProcess, etc.) | Add commands such as `SetAIMode(audit/warn/block)` and `DisableChannel`; sign commands |
| Telemetry pipeline | Ingestion (gRPC), Kafka `events.raw`, Orchestrator, `events.enriched`, Storage/Realtime | Add topic `dlp.findings`; keep spans/hashes, not raw text |
| Correlation and threat detection | Orchestrator with sliding windows and 5 patterns; `detected_threats` | Add patterns: `ai_exfil_attempt`, repeated override, gateway bypass, canary hit |
| Dashboards | React 19 UI: events, threats, web reports, realtime WebSocket | New AI-protection pages and the control panel |
| Documents | `file_control` mirror formats and text extraction (txt, doc, docx) | Add fingerprint matching, labels, OCR (currently a placeholder) |

**Gaps and risks.** The README calls this an MVP; several modules are placeholders (OCR, audio recognition) and credentials are env-based, so hardening (agent authentication, signed updates, tamper protection) comes first. The agent is a thin client: keep heavy models off the endpoint and ship only tier 1 and small hash indexes. Keyword blocking and process kill are blunt; for AI traffic prefer *warn / override / redact* to reduce user friction.

**Best first use:** Platform 2 is the **sensor and incident backbone** (Phases 2-3) and can host the workspace UI if you prefer Go/Kafka for telemetry volume.

### 7.3 Recommended split

- **AI Protection Core (new):** gateway, detection service, policy engine, label/fingerprint index, contracts. Go for the gateway (streaming, concurrency), Python for detection models (ONNX/PyTorch), shared protobuf contracts.
- **Platform 2:** endpoint agent, extension distribution, telemetry, correlation, analyst UI.
- **Platform 1:** protected workload, approval/exception workflows, label ownership via scopes, document ingestion.
- One identity/RBAC source and one audit-trail format. Pick as UI shell whichever your team ships faster; the contracts keep that choice swappable.

## 8. Master plan

| Phase | Duration (est.) | Scope | Exit criteria (proposed) |
| --- | --- | --- | --- |
| **0. Foundations** | 2-3 weeks | Data inventory and classes, threat model, label taxonomy, legal review, build the **evaluation corpus** (RU/EN, per class, must-block / must-allow), define contracts | Corpus with at least a few hundred examples per critical class; contracts reviewed |
| **1. Gateway MVP** | 6-8 weeks | OpenAI-compatible gateway, T1 detectors, Presidio + custom recognizers (local IDs), GLiNER-class NER, pseudonymization vault, audit mode, per-key policy, Platform 1 integrated | Recall at or above target on critical classes in the corpus; p95 added latency within budget; no raw content in logs |
| **2. Endpoint + browser** | 8-10 weeks | Agent paste/file hooks calling the Detection service, browser extension, shadow-AI discovery, dashboards v1, action ladder, kill switch | Pilot group in audit then warn; override and false-positive rates tracked |
| **3. Labels and fingerprints** | 8-12 weeks | Label ingestion, auto-labelling, fingerprint index, file watcher, markings, canaries, routing by label (local model for Restricted) | Excerpt of a labelled document recognised after reformatting; label-routing demo |
| **4. Classifier + judge + analyst copilot** | 6-8 weeks | Multi-label data-class model, local judge for the grey zone, copilot on redacted events, continuous evaluation | Measured gain over T1+T2; judge never overrides hard blocks |
| **5. Policy-as-code and hardening** | 6-8 weeks | Git policies, CI on corpus, rings, exceptions workflow, signed policies/updates, red-team exercise, runbooks, disaster recovery | Red-team report with remediations; rollback tested |

Order rationale: gateway first (fastest control, covers developer/API traffic, immediately protects Platform 1), endpoint second (covers the human paste path), labels third (needs the endpoint and the corpus), AI-heavy components last (they need data and a baseline to beat). Durations assume a small dedicated team and will move with team size.

**Rollout rule for every control:** audit, warn, block with override, block, per data class, promoted only on measured false-positive rates.

## 9. Technical recommendations

1. **Own the evaluation set from day one.** Vendor guidance to test against known-good/known-bad corpora applies. Version it in Git; CI fails when recall on critical classes drops.
2. **Latency budgets and fail modes are product decisions.** Write them per data class before coding.
3. **Normalize before detecting:** Unicode NFKC, homoglyph folding, base64/hex/URL decoding with a depth limit, archive and document unpacking, code/table/log parsers, OCR for images.
4. **Session-level detection:** accumulate entities across turns and clipboard events; single-message checks miss split leaks.
5. **Streaming:** scan the outgoing request fully before forwarding; scan responses per chunk with a small look-behind, with a defined policy for mid-stream blocks.
6. **Tool and agent traffic:** inspect tool-call arguments and tool results; run injection detection on retrieved/inbound content; give agents scoped, short-lived keys issued by the gateway. Provider keys live only in the gateway.
7. **Provider terms matter as much as filters:** use enterprise/zero-retention agreements and region options for anything that passes the filter; record provider and model per request.
8. **Local fallback:** a self-hosted model for Restricted data removes the hardest policy conflict.
9. **Evidence minimization:** hashes and spans by default; encrypted, time-boxed raw capture only via break-glass; retention limits per class.
10. **Observe the detector itself:** drift in language/format mix, per-detector hit rate, confidence histograms, shadow-mode comparison when swapping models.
11. **Sign everything that reaches an agent:** policies, commands, updates, extension builds.
12. **Avoid TLS-interception-first and cloud judges** on the sensitive path (see 4.1, 4.5).
13. **Report recall per class and language,** not one overall number. Local identifiers (national IDs, tax numbers, internal codes, plant and part numbering) need explicit recognizers with checksum rules.

## 10. Legal and organizational notes (verify with counsel)

- Employee monitoring (keyboard, clipboard, screenshots) is legally sensitive. In the EU/NL expect a data-protection impact assessment, proportionality and minimization requirements and, in the Netherlands, works-council involvement for monitoring systems. Platform 2 includes keystroke and screenshot capture; the AI-protection scope should avoid those and use content-targeted, event-based inspection.
- If employees or data subjects are in Russia, personal-data localization and cross-border transfer rules affect where detection, vaults and evidence stores may run and which external APIs may receive data. Check before choosing providers and hosting.
- Make the policy visible to employees (what is inspected, why, what is stored); transparency also lowers bypass behaviour.

## 11. Open questions and what I could not verify

- No public benchmark of PII/NER or guard-model performance on **Russian industrial text** was found; assume you must build it.
- Several figures come from vendor blogs, community forum answers or single-author preprints (85% paste efficacy, judge latencies, 95% classifier accuracy). Use them as hypotheses.
- Product features change quickly; confirm current capabilities and licensing of any vendor before depending on it. I did not verify AWS Bedrock Guardrails in depth.
- Decisions needed from you: deployment model (fully on-prem or hybrid), supported OS for agents, which providers are "approved", label taxonomy owners, which of the two UIs hosts the workspace, and team size.

## 12. Sources consulted

- Microsoft Learn: *Shadow AI data-leak deployment model, step 3*; *Purview data security for generative AI apps*; *Sensitivity labels* and *Copilot with sensitivity labels*; Microsoft Tech Community posts on paste-to-browser DLP and Purview at RSA 2026; a Tech Community forum thread on AI-site paste rules (Apr-May 2026).
- Google Cloud: *Model Armor overview* and Sensitive Data Protection integration.
- Cloudflare blog (shadow AI with Cloudflare One; SASE for AI); Zscaler blog and white paper on shadow AI and AI content filtering; vendor comparison articles (dope.security).
- Presidio / GLiNER ecosystem; Fastino Labs, *GLiNER2-PII* (arXiv 2605.09973).
- Harsh et al., *Benchmarking Open-Source Safety Guard Models* (arXiv 2605.28830); SBSeg 2026 comparison of runtime LLM guardrail architectures; practitioner guardrail guides.
- GovTech Singapore, *Prompt Attack Detection with LLM-as-a-Judge* (arXiv 2603.25176); Splunk, *LLM judges vs SLM judges*; Dobrovolskyi, *TorchSight* (arXiv 2605.20368); Google patent US12430464B2 on LLM-assisted DLP rule generation.
- Your two uploaded READMEs (Knowledge & Work-Process Platform; DLP/EDR Platform MVP).
