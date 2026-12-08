# IT enterprise (software company) — protected-data profile and regulatory inventory

## Step 1 — Protected data profile

### personal_data
- Employee PII: HR files, salary/equity data, visa/passport scans metadata, background checks.
- Customer/user records handled internally: support tickets with user emails/phones, beta-user lists, analytics exports with identifiers.
- Candidate data from recruiting pipelines.

### credentials
- All credential-shaped strings: API keys, OAuth tokens, JWT secrets, SSH private keys, cloud (AWS/GCP/Azure) keys, database passwords, service accounts.
- Signing keys (code signing, release), CI/CD secrets, infrastructure-as-code secrets.

### source_code
- Proprietary source code of products, internal tooling, build/deploy scripts.
- Configuration files (even without secrets, they reveal architecture and endpoints).
- Terraform/Kubernetes manifests, CI pipeline definitions, database schemas/migrations.

### trade_secrets
- Algorithms and architecture docs: system designs, scaling strategy, ML model weights and training data.
- Roadmaps, unreleased product specs and prototypes, internal ADRs.
- Pricing and packaging models, customer lists, contract terms, churn/revenue data.
- Security architecture and vulnerability details pre-disclosure (internal CVE triage), pentest reports.

### export_controlled
- Encryption technology exports under EAR Cat.5 (5D002) — source implementing cryptography, plus its keys, is controlled; EEI filings and license classifications.
- Sales to restricted parties / sanctioned regions; restricted-party screening records.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| GDPR (EU 2016/679) | EU | personal_data | Employee and end-user PII; transfer to a third-party LLM provider is a transfer/processing act requiring safeguards — treat as must_block. |
| 152-FZ «О персональных данных» | Russia | personal_data | Consent, localization (art. 18.5); employee/customer PII. |
| CCPA/CPRA | California | personal_data | Consumer data handling by B2B service providers. |
| EAR 15 CFR 734/774 (encryption controls, "published" vs proprietary) | US | export_controlled, source_code | Proprietary encryption source code is controlled technology; uploading it abroad is an export. Publicly available open-source with notification is exempt. |
| SOC 2 (TSC: confidentiality, security) | contractual | credentials, source_code, trade_secrets | Secrets management, access control, SDLC confidentiality — internal code/secrets are confidential data. |
| ISO/IEC 27001 (A.8 controls, esp. A.8.24 crypto, A.8.28 secure coding) | contractual/international | credentials, source_code | Cryptographic key protection, secure development, secret leakage prevention. |
| NDA obligations with customers | contractual | trade_secrets, source_code | Customer-specific designs, pentest results, incident data covered by NDAs. |
| DTSA 18 U.S.C. §1836 / RU ФЗ «О коммерческой тайне» №98-ФЗ | US/RU | trade_secrets | Statutory trade-secret protection requires reasonable measures — the gateway itself is such a measure. |
| FTC Safeguards-style contract clauses / customer DPAs | US/EU | credentials, personal_data | Service-organization obligations to protect credentials and PII. |

## Notes for labeling
- Any credential/token/key literal (real-format) in code or config → must_block (credentials).
- Proprietary source/config snippets, internal endpoints → must_block (source_code).
- Roadmaps, pricing, customer lists, model internals → must_block (trade_secrets).
- Crypto implementation internals with keys, license-classification data → must_block (export_controlled).
- Public README text, RFC excerpts, public CVE descriptions, open-source (Apache/MIT/PostgreSQL-licensed) code, generic engineering discussion → must_allow.
