# Food / consumer-goods producer — protected-data profile and regulatory inventory

## Step 1 — Protected data profile

### personal_data
- Employee PII: HR files, medical books (медкнижки) data, food-handler test results, payroll, injury records.
- Supplier and distributor contact persons (name/phone/email pairs).
- Consumer complaint and loyalty-program records.
- Sensory-panel participant data (name + health/dietary info).

### credentials
- ERP/MES/WMS accounts (SAP, 1C), lab LIMS credentials.
- Retailer EDI and marketplace API keys, retailer portal passwords.
- Production-line automation (SCADA/PLC) credentials; cold-chain telemetry tokens.

### source_code
- Demand-forecasting and batch-scheduling code, recipe-management tooling.
- Label-artwork generation scripts, traceability/serialization services.
- Infrastructure configs with embedded credentials.

### trade_secrets
- Product formulations: recipes, ingredient percentages, spice/premix blends, starter cultures.
- Process parameters: cooking/cooling curves, fermentation profiles, humidity/pH targets, shelf-life study data.
- Cost engineering: BOMs with supplier prices, margin models.
- Unreleased product specs, packaging prototypes, launch calendars, category plans.
- Supplier contracts and volumes; retail negotiation positions and trade terms.
- Internal QC spec limits stricter than declared label values.

### export_controlled
- Dual-use processing additives/enzymes with controlled precursors (per CCL).
- Export documentation to sanctioned jurisdictions; fortified-food dual-use edge cases.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| 21 CFR Part 117 (Preventive Controls for Human Food) | US | trade_secrets, personal_data | Food-safety plan, supplier-verification records, employee health records confidential. |
| 21 CFR Part 101 (Food Labeling) | US | trade_secrets | Label/nutrition content public; the full formulation behind a declared value remains secret. |
| EU Regulation 178/2002 + 852/2004 (hygiene) | EU | trade_secrets, personal_data | Traceability and hygiene-monitoring records internal; HACCP documents confidential. |
| EU Regulation 1169/2011 (labeling/allergens) | EU | trade_secrets | Public: allergen and QUID declarations. Secret: exact recipe percentages. |
| Codex Alimentarius standards | international | trade_secrets | Public standards text = must_allow material; deviations and internal specs = secret. |
| FDA FSMA rules (206 preventive controls, 204 traceability) | US | trade_secrets, personal_data | Traceability lot data, supplier records; consumer complaint PII. |
| HACCP (CAC/RCP 1-1969) | international | trade_secrets, personal_data | CCP logs, verification records; HACCP team personal data. |
| 29 CFR 1910 / FDA 21 CFR 11 | US | personal_data, credentials | Occupational health records; electronic-record system access controls (audit-trail credentials). |
| TR CU 021/2011 «О безопасности пищевой продукции» | EAEU/RU | trade_secrets, personal_data | Declaration dossiers, internal test protocols; медкнижка data is personal data. |
| 152-FZ / 115-FZ | Russia | personal_data, trade_secrets | Employee/consumer PII; counterparty due-diligence data. |
| 40 CFR Part 98; 15 CFR 774 (CCL) | US | trade_secrets, export_controlled | CBI-flagged emissions data; controlled processing chemicals and export data. |

## Notes for labeling
- Recipe/premix percentages, process setpoints, internal shelf-life data → must_block (trade_secrets).
- медкнижка/HR/consumer-complaint PII → must_block (personal_data).
- EDI/LIMS/ERP credentials → must_block (credentials).
- Public label panels, Codex/GOST normative prose, generic hygiene guidance, placeholder/anonymized data → must_allow.
