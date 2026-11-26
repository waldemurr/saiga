# ADR-003: Vault as a separate service (A3)
Status: Accepted, 2026-11-26. Review by: 2027-02-12. Open questions: docs/adr-open-questions.md (hosting, D2).

## Context
Pseudonymization (research 4.2) is only useful if the user sees real values in the answer, so mappings must be kept, protected and expired. A session is a conversation with history. The mapping store is the most sensitive component Core owns.

## Decision
- Separate service with its own interface (put, restore, destroy_session), deployed together with the gateway in v1.
- Per-session data key (AES-256-GCM, envelope: wrapped by a tenant KEK). Entries encrypted at rest; AAD = tenant|session|placeholder. TTL per entry, never beyond session TTL. Destroying the session key crypto-shreds all its entries.
- Placeholders are LLM-tag style (`<PERSON_7>`), deterministic within a session (same value, same placeholder, via `value_hmac`).
- Restore accepts a placeholder only if a matching active VaultEntry exists for the same session (membership check). Anything else is `foreign_placeholder` (model-generated or user-typed). Placeholder-shaped strings in user input are treated as foreign, not as issued.
- Behavior on unrecoverable or foreign placeholders is policy: `warn | block | pass_with_marker`, resolved at company/team/sprint scope (`Policy.placeholder_policy`); not hardcoded.
- Hosting is chosen at deployment (process memory, company on-prem API, our hosted service) behind one storage interface.
- Scalability by construction: all access keyed by `session_id`; no cross-session queries; stateless gateway.

## Alternatives
- Vault inside the gateway process: simplest, but couples key handling to the proxy and blocks hosting choice. Rejected.
- Stateless reversible tokens (ciphertext inside the placeholder): no server state, but ships ciphertext to the provider and breaks when the model rewrites tokens. Rejected.
- Non-reversible hashing: no vault, but answers contain placeholders forever. Rejected for the default; remains a valid per-rule action (`mask`).

## Consequences
- In-memory hosting means one node and loss on restart; acceptable for a pilot, must be stated in the deployment guide, and sessions then expire by definition.
- The vault is a high-value target: it gets its own role/credentials, rate limits on restore, and an event on destroy.
- `restore` outcomes are recorded as Redactions (`method=restore`) so unrecoverable rates are measurable.

## Revisit when
Hosting option is chosen; unrecoverable or foreign rate in pilot exceeds an agreed threshold (proposed: 2% of restores); multi-node deployment starts; D2 decision on selective pseudonyms or rephrasing lands.
