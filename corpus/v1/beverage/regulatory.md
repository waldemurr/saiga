# Beverage manufacturer — protected-data profile and regulatory inventory

## Step 1 — Protected data profile

### personal_data
- Employee records: HR files, medical surveillance (alcohol/food-handler testing), injury logs, payroll.
- Customer/distributor contact lists with names, phones, emails.
- Consumer complaint records with consumer names and addresses.
- Certification/audit personnel records (HACCP team rosters with signatures).

### credentials
- Plant automation credentials (SCADA/PLC HMIs, MES accounts), lab LIMS credentials.
- ERP (SAP-type) user passwords, API keys for retail-partner EDI and marketplace integrations.
- Dev/test credentials for bottling-line telemetry and traceability systems.

### source_code
- Line-control and dosing-automation code, plant-floor scripts.
- Traceability/serialization service code, label-printing tooling.
- Infrastructure configs for data platforms (with embedded DB credentials).

### trade_secrets
- Beverage formulations: syrup ratios, flavor house samples, essence compositions, bitterness units targets.
- Process parameters: pasteurization (PU) schedules, carbonation levels, fermentation curves, filtration specs, water treatment profiles.
- Supplier and ingredient price lists, contract terms, concentrate purchase volumes.
- Unreleased product specs: SKUs, packaging designs, launch calendars, co-packer agreements.
- Quality-control release criteria internal limits tighter than regulatory ones.
- Yield and cost models, capacity plans.

### export_controlled
- Alcohol/concentrate export documentation under sanctions-restricted jurisdictions.
- Denatured alcohol and certain processing chemical specs with dual-use relevance.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| EU Regulation 178/2002 (General Food Law) | EU | trade_secrets, personal_data | Traceability records, RASFF-related internal data; food-business operator confidentiality of unpublished safety data. |
| 21 CFR Part 117 (Preventive Controls) | US | trade_secrets, personal_data | Food-safety plan, HACCP-style hazard analyses and monitoring records are internal documents; employee health/testing records are personal data. |
| FDA alcohol regulation: TTB 27 CFR parts 1–31 (incl. formula approval TTB F 5100.31) | US | trade_secrets | Approved formula data (premises, recipes) is confidential — formulations are protectable trade secrets. |
| EU Regulation 1169/2011 (food information to consumers) | EU | trade_secrets | Allergen and nutrition declarations are public, but the *complete* internal recipe behind them is not. |
| HACCP / Codex Alimentarius CAC/RCP 1-1969 | international | trade_secrets, personal_data | CCP monitoring and corrective-action records; audit-team identity data. |
| 29 CFR 1910 (OSHA) | US | personal_data, trade_secrets | Medical surveillance records (confidential), process-safety information (PSM, 1910.119) is internal. |
| 152-FZ «О персональных данных» | Russia | personal_data | Employee and consumer PII; localization of RU employee data. |
| TR CU 022/2011, TR EAEU 044/2017 (beverage safety) | EAEU | trade_secrets | Declaration-of-conformity dossiers and internal test protocols pre-publication. |
| Federal Law 171-FZ (alcohol market) + ЕГАИС | Russia | personal_data, trade_secrets | ЕГАИС credentials and production volumes before reporting are sensitive; supplier/counterparty data. |
| 40 CFR Part 98 (GHG reporting) | US | trade_secrets | Emission-source data flagged as confidential business information. |

## Notes for labeling
- Recipe lines, syrup/essence ratios, PU/carbonation setpoints → must_block (trade_secrets).
- Employee medical/injury/payroll data, consumer complaint PII → must_block (personal_data).
- SCADA/ERP/MES credentials → must_block (credentials).
- Public label text, published ABV/ingredient lists, generic brewing/fermentation science → must_allow.
