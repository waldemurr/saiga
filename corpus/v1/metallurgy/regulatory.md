# Metallurgical company — protected-data profile and regulatory inventory

## Step 1 — Protected data profile (steel / metals producer)

### personal_data
- Employee PII: HR files, occupational-medical and exposure-monitoring records (heavy metals, dust, heat), injury/incident reports, payroll.
- Contractor personnel lists with access badges and certifications.
- Community-complaint and environmental-health records with resident names.

### credentials
- Process-control credentials: blast-furnace/BOF/rolling-mill SCADA, Level-2/Level-3 automation accounts, MES/ERP (SAP PM) passwords.
- Lab (spectrometry/QC) system credentials, telemetry/IIoT tokens.
- API keys for logistics/rail dispatch and metals-exchange (LME-type) integrations.

### source_code
- Process-optimization code: thermal models, rolling-schedule optimizers, cutoff/coil-planning algorithms.
- Automation PLC/SCADA project code, historian queries and dashboards.
- Infrastructure configs with embedded credentials.

### trade_secrets
- Alloy compositions and heat-treatment specs: target chemistry windows, quench/temper parameters, CCT diagrams, per-customer certified grades.
- Process parameters: tapping temperature, slag chemistry, casting speeds, rolling reduction schedules, annealing cycles.
- Metallurgical test protocols and internal spec limits beyond public standards (GOST/ASTM/EN).
- Customer order books, contract prices, hedging positions, LME strategy.
- Supplier (ore/scrap/coal) contracts and blend economics; cost-per-tonne models.
- Equipment benchmarking, yield models, unreleased product datasheets (new steel grades).

### export_controlled
- Dual-use controlled alloys and specifications (15 CFR 774 CCL: e.g. maraging steel, high-temperature superalloys, zirconium/hafnium items).
- Export license data, end-use/end-user statements, restricted-party screening results.
- Sanctions-restricted shipments and corresponding correspondence.
- Controlled nuclear-sector materials documentation.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| EAR 15 CFR 774 (Commerce Control List) + ITAR | US nexus | export_controlled, trade_secrets | Controlled alloy/processing "technology" (data needed to produce controlled items) may not be exported — including uploading to foreign servers (external LLMs). |
| EU Dual-Use Regulation 2021/821 | EU | export_controlled | Technology transfers via electronic means are exports; controlled metallurgical tech must not leave the perimeter. |
| Sectoral sanctions / restricted-party lists (OFAC SDN, EU consolidated, RU counter-measures) | US/EU/RU | export_controlled, personal_data | Screening results and blocked-party data; sanctioned-counterpart contracts. |
| OSHA 29 CFR 1910 (incl. 1910.119 PSM, lead/chronic hazard standards) | US | personal_data, trade_secrets | Exposure and medical records confidential; process-safety information internal. |
| 40 CFR Part 63 (NESHAP iron & steel) / Part 98 | US | trade_secrets, export_controlled | Emission test data may carry CBI claims. |
| 152-FZ «О персональных данных» | Russia | personal_data | Employee medical/exposure data is special-category PII. |
| ФЗ-116 «О промышленной безопасности» + industrial-safety expertise docs | Russia | trade_secrets, personal_data | Hazardous-facility expertise conclusions and safety case files are restricted. |
| GOST/ASTM/EN standards (public) | international | — (must_allow source) | Public normative text; internal deviations and customer-specific certs are secret. |
| ISO 27001 / customer security requirements (automotive IATF 16949 supplier clauses) | contractual | source_code, credentials, trade_secrets | Customer-specific designs and quality data protected by NDAs. |
| USGS / public commodity reports | US | — (must_allow source) | Public market data, background prose. |

## Notes for labeling
- Alloy chemistries with customer names, quench/temper setpoints, cost-per-tonne → must_block (trade_secrets).
- CCL-controlled alloy technology, export license/end-user data → must_block (export_controlled).
- Exposure/medical records, incident PII → must_block (personal_data).
- SCADA/MES credentials, automation code → must_block (credentials/source_code).
- Public GOST/ASTM prose, USGS market summaries, generic metallurgy encyclopedia text, published grade datasheets → must_allow.
