# ADR-002: Single deployment, split-ready (A2)
Status: Accepted, 2026-11-26. Review by: 2027-03-15 (after first pilot latency data), plus trigger.

## Context
Research section 6/9 proposed Go gateway plus Python detection. With two people, two runtimes, two deploy pipelines and an RPC hop are pure cost until measured need. Presidio and GLiNER are Python libraries.

## Decision
One deployable unit until a trigger fires. Detection is behind a narrow interface `detect(DetectRequest) -> DetectResponse` (contracts/v0/detect.schema.json), in-process now. The vault is a separate service within the same deployment (ADR-003).
Triggers (any one):
1. p95 added latency exceeds the budget for the 1 KB or 10 KB bucket (C2) in pilot-like load, after profiling and tuning.
2. Gateway scaling is blocked because the detection process cannot scale independently of the I/O-bound proxy.
3. A GPU pool is needed separately from the CPU gateway.

## Alternatives
- Go gateway + Python detector from day one: best steady-state performance, highest early cost; rejected as preemptive.
- Python everywhere forever: simple, but no exit; rejected, hence the interface and contract rules.

## Consequences
- Implies the v1 deployable is Python (ASGI), since Presidio/GLiNER are Python. To confirm with the team (see handoff note).
- Contract rules in contracts/v0/README.md section 5 are mandatory: no in-process shortcuts (shared objects, global state), `deadline_ms` on every call, engine reports `detector_status` with `covered_classes`.
- Latency is measured per stage from day one (`Request.latency`, `Decision.latency`), otherwise the trigger cannot be evaluated.
- Blocking CPU work must not run on the proxy event loop (worker pool/process pool), or trigger 2 fires on day one.

## Revisit when
Any trigger fires; or the first review date passes with latency data showing more than 50% headroom in all buckets (then record that the split is not needed yet and set the next review).
