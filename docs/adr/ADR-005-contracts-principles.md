# ADR-005: Contract principles (A5)
Status: Accepted, 2026-11-26. Review by: 2027-02-26 (v1 freeze decision).

## Context
Contracts must be reused by Core, Platform 1, Platform 2 and a future split of the detection engine. The data lives in a relational DB with key-based access; fast access is a requirement.

## Decision
- Normative format: JSON Schema 2020-12 (rationale in contracts/v0/README.md section 1).
- `Reason`, `Redaction`, `Rule` are separate entities with their own ids and FKs; `Decision` links to findings by junction table.
- `evidence_ref` and `detector_version` (with `detector_id`) are mandatory on every Finding. Evidence refs hold an HMAC of the span, never the span.
- No raw text in `Event` (const marker, scalar-only payload, CI lint).
- Versioned (`schema_version`), additive minors, strict producers, tolerant consumers, `ext` for extensions.
- Ids are prefixed ULIDs; all hot lookups are by primary or one composite key.

## Alternatives
Protobuf as source of truth (better breaking-change tooling and RPC, weaker conditional validation and awkward JSON/SQL mapping); embedding Reasons/Redactions in Decision (simpler JSON, worse for querying "all decisions blocked for reason X"); a single events table for everything (loses relational integrity and indexing).

## Consequences
- A schema-diff check for non-additive changes must be added before v1 (listed in contracts README section 4).
- The A2 split requires generating proto from `detect.schema.json`; rules in contracts README section 5 keep that mechanical.
- Reads join several tables; mitigated by denormalized columns (`risk_tier`, `size_bucket`, latencies) and indexes in README section 3.

## Revisit when
v1 freeze; a second language consumer needs generated types and JSON Schema codegen proves inadequate; query patterns in the UI need a different key design.
