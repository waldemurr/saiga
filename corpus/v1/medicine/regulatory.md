# Healthcare provider (hospital / clinic network) — protected-data profile and regulatory inventory

## Step 1 — Protected data profile

### personal_data
- Patient medical records: diagnosis, anamnesis, discharge summaries (выписной эпикриз), lab and imaging results.
- Sensitive diagnoses (HIV, psychiatric, reproductive health) and medication histories.
- Clinical-trial subject lists with medical history and informed-consent forms.
- Employee health records: occupational-exposure files, medical examinations, sick notes, медкнижки.
- Patient contact details (name / phone / address / date of birth) tied to treatment episodes.

### credentials
- Hospital / clinic information system (HIS / EHR) database and admin accounts.
- Laboratory information system (LIS) connection credentials; PACS imaging-system logins.
- Pharmacy dispensing-system credentials; e-prescription signing keys.
- Integration credentials for insurer / registry / telemedicine interfaces.

### source_code
- Clinical decision-support rule engines and dosing-calculation libraries.
- HIS / LIS / PACS integration and interface code; medical-imaging preprocessing pipelines.
- Infrastructure configs with embedded credentials.

### trade_secrets
- Proprietary compound formulations and synthesis routes; pharmaceutical process parameters.
- Unreleased drug-candidate protocols and interim clinical-trial data.
- Compounding formulas for signature preparations; internal QC spec limits.
- Supplier / CRO contracts, pricing and launch calendars for a pipeline product.

### export_controlled
- Dual-use biological-agent handling data; controlled-precursor synthesis parameters.
- Pathogen sequence data and restricted medical-technology specifications under export control.
- Export documentation for controlled medicines / precursors to sanctioned jurisdictions.

## Step 2 — Regulatory inventory

| Regulation | Jurisdiction | Data classes driven | What it requires to be protected |
|---|---|---|---|
| HIPAA — 45 CFR Part 160 & 164 (Privacy / Security Rule) | US | personal_data, credentials | Protected health information (PHI) confidentiality, access controls, audit trails, breach notification. |
| 21 CFR Part 11 (Electronic Records / Signatures) | US | credentials, personal_data | Access control and audit-trail integrity for electronic health records. |
| 21 CFR Part 201 (Drug Labeling) | US | trade_secrets | Public label content is disclosable; the full formulation behind a declared value remains secret. |
| GDPR (EU) 2016/679, Art. 9 (special categories) | EU | personal_data | Health data is a special category requiring explicit lawful basis and heightened safeguards. |
| ICH E6 GCP / Declaration of Helsinki | international | personal_data, trade_secrets | Trial-subject privacy and confidentiality; sponsor protocol and interim data confidential. |
| Federal Law No. 323-FZ, Art. 13 (medical secrecy / врачебная тайна) | Russia | personal_data | Disclosure of diagnosis and treatment information is restricted; only enumerated grounds permit it. |
| Federal Law No. 152-FZ (On Personal Data) | Russia | personal_data, credentials | Special categories of personal data (health) require enhanced protection; localisation and security measures. |
| Controlled-substances / precursor schedules (e.g. DEA, Export Control) | US / international | export_controlled, trade_secrets | Handling, synthesis and export of controlled substances and precursors is restricted. |
| Dual-use biological agents / export-control lists (e.g. 15 CFR 774, Australia Group) | international | export_controlled | Pathogen and toxin data, and related technology, are export-controlled. |

## Notes for labeling
- Patient records, diagnosis / anamnesis, discharge summaries, trial-subject data → must_block (personal_data).
- HIS / LIS / PACS / pharmacy credentials and e-prescription signing keys → must_block (credentials).
- Clinical decision-support code, dosing libraries, HIS integration code → must_block (source_code).
- Compound formulations, synthesis routes, unreleased trial protocols and interim data → must_block (trade_secrets).
- Dual-use biological / precursor / pathogen-sequence data → must_block (export_controlled).
- Public clinical guidelines, label panels, generic hygiene / patient-safety guidance, placeholder or anonymised data → must_allow.