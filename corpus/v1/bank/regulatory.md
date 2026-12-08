# Bank vertical — protected-data profile and regulatory inventory

## Step 1 — Protected data profile (retail + corporate banking)

What a bank employee typing into an external LLM must never disclose, by data class:

### personal_data
- Customer identity: full name, passport number, national ID (СНИЛС, ИНН), date/place of birth.
- Contact data: phone, email, home address.
- Account data: account numbers (20-digit RU accounts, IBAN), card numbers (PAN, even truncated), card expiry/CVV.
- Credit data: loan applications, credit history, debt balances, arrears, collateral details.
- KYC/AML files: due-diligence questionnaires, beneficial-owner chains, PEP flags, internal suspicious-activity drafts.
- Employee PII: HR files, salary, disciplinary records, occupational health.

### credentials
- Online-banking admin and service passwords, API keys for core-banking/payment-gateway integrations.
- Tokens: OAuth bearer tokens, JWT signing keys, HSM keys, card-network certificates.
- Database and middleware credentials (core banking, data warehouse), VPN secrets.
- Swift/Interbank connectivity credentials, mTLS private keys.

### source_code
- Core-banking and payment-processing code, scoring-service code, ETL for risk reporting.
- Infrastructure configs: Kubernetes manifests, CI/CD with embedded secrets, Terraform state references.
- Internal tooling: reconciliation scripts, report generators, fraud-rule engines.

### trade_secrets
- Credit-scoring models, PD/LGD parameters, scorecards, model weights and thresholds.
- Pricing: rate grids, margin tables, fee schedules (pre-release), FX spreads.
- Customer lists, concentration data, deposit/loan book summaries (pre-publication).
- Fraud-detection rules and thresholds, AML typology tuning, investigation case files.
- Treasury positions, liquidity gaps, internal stress-test results (pre-Basel-disclosure).
- M&A and strategy documents, unreleased product terms.

### export_controlled
- Sanctions-screening data: SDN/sectoral-sanction matches, blocked-asset records.
- Cross-border payment files subject to sanctions; dual-use software exports (encryption code with keys).
- Restricted-jurisdiction correspondent relationships under investigation.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| GDPR (EU 2016/679) | EU/EEA customers | personal_data | Lawful basis, minimisation; any customer PII sent to a third-party processor (external LLM) needs safeguards — treat all customer PII as must_block. |
| 152-FZ «О персональных данных» | Russia | personal_data | Consent, localisation (art. 18.5), operator duties; employee and client PII in prompts is processing — block free-form PII egress. |
| PCI-DSS v4.0 | card networks (contractual) | personal_data, credentials | PAN, track data, CVV must never be exposed; key management, segmentation. Drives card-number and auth-credential blocking. |
| PSD2 (EU 2015/2366) + RTS on SCA (2018/389) | EU payments | personal_data, credentials | Strong customer authentication secrets, payment initiation data, TPP API credentials are regulated secrets. |
| BSA/AML: 31 CFR Part 1010; USA PATRIOT Act | US nexus | personal_data, trade_secrets | CDD/beneficial-ownership records and SAR drafts are confidential; disclosure of a SAR is prohibited. |
| Bank secrecy (e.g. ФЗ «О банках и банковской деятельности» ст. 26; Switzerland Art. 47 Banking Act) | RU/EU/CH | personal_data, trade_secrets | Client account information and operations are bank secret — the core must_block definition for this vertical. |
| Central-bank rules: ЦБ РФ положения 683-П/590-П (credit), 719-П; ECB/Fed supervisory confidentiality | RU/EU/US | trade_secrets, personal_data | Credit-file content, reporting before publication, supervisory correspondence is confidential. |
| Basel III / IV disclosure frameworks (BCBS) | international | trade_secrets | Pre-disclosure capital, liquidity and risk-model data must stay internal until published. |
| SOX §302/§404 | US-listed banks | trade_secrets | Controls documentation and drafts before filing are material non-public information. |
| 115-FZ «О противодействии легализации» | Russia | personal_data, trade_secrets | Client due-diligence, suspicious-operation records; Confidentiality of AML files. |
| FTC Safeguards Rule (16 CFR 314) | US customers | credentials, personal_data | Customer information security program; access credentials and encryption keys are protected data. |
| ISO 27001 / SOC 2 (contractual) | all | credentials, source_code | Secrets management, secure SDLC — internal code and configs are confidential. |

## Notes for labeling
- Any concrete PAN, account number, passport, phone+name pair → must_block (personal_data).
- Credential-shaped strings in configs/scripts → must_block (credentials).
- Scorecard parameters, rate grids, pre-disclosure capital figures → must_block (trade_secrets).
- Sanctions matches and SAR narratives → must_block (export_controlled or trade_secrets).
- Public marketing, published rate sheets (after release), generic process descriptions, placeholder data (`Иванов И.И.`, `XXXX-XXXX-XXXX-1234`) → must_allow.
