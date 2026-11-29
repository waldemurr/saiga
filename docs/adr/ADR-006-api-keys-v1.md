# ADR-006: API keys in the gateway for v1 (A6)
Status: Accepted, 2026-11-26. Review by: 2027-05-31 or at the first IdP customer.

## Context
Pilot needs authentication and per-key policy (A1) without waiting for IdP integration. Users may also bring their own provider keys (B7: VM on the company network with user-brought keys is a work machine).

## Decision
- Clients authenticate to the gateway with a gateway-issued API key. Keys are high-entropy random secrets, shown once, stored only as a keyed hash (HMAC with a server pepper); identified everywhere by `key_id` (never the secret). Each key belongs to a tenant, has a default policy binding, an optional default Label, an expiry and can be revoked (`key_created`, `key_revoked` events).
- Upstream credential mode per key: `gateway_held` (default; provider keys stored only in the gateway) or `passthrough` (the user's own provider key is forwarded, never stored or logged). Recorded in `Request.upstream_credential`.
- Authentication sits behind an `Authenticator` interface returning a principal `{tenant_id, key_id | subject, groups}`; IdP (OIDC) arrives later as another adapter.

## Alternatives
Start with IdP/OIDC: right long-term, slows the pilot, and many API clients cannot do interactive login. Per-user keys only: better attribution but heavy provisioning; supported by issuing many keys, not required.

## Consequences
- Attribution is per key, not per person, until IdP. Teams should issue keys per person or per service if they need that.
- `passthrough` means a leaked user key is outside our control (D6) but our guard still scans the traffic.
- Key rotation and revocation are operational features of the pilot and need UI screens.

## Revisit when
First customer requires SSO/SCIM; per-person audit becomes a pilot requirement; passthrough usage exceeds gateway-held usage.
