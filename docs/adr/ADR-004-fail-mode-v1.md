# ADR-004: Fail-mode v1 (A4)
Status: Accepted as a flagged default, 2026-11-26. Review by: 2027-01-29.

## Context
Security takes priority over comfort (C2, D2), but a hard fail-closed gateway gets bypassed (B1: strict prohibition is an anti-pattern). Detectors differ in cost and risk; some will be unavailable at times (model not loaded, timeout).

## Decision
When a detector is unavailable or exceeds its deadline:
- If it covers any class in `fail_mode.high_risk_classes`: **block**.
- Otherwise (low-risk or unknown): **fail-open with warning**: forward, emit `detector_unavailable` (severity warn) to security, warn the user.
`Reason.code` is `fail_mode_block` or `fail_mode_open`; `Decision.fail_mode_applied` records it.
The behavior is configured per policy in `fail_mode` and tied to a named flag (`flag_id`) with `review_by`. After `review_by` the gateway keeps behaving the same and emits `config_flag_expired` at start and daily until someone reviews and renews the flag.

## Alternatives
- Fail-closed for everything: strongest, but makes every model hiccup an outage and trains users to bypass.
- Fail-open for everything: simplest, but silently drops protection for credentials and national IDs.
- Expiry that flips behavior: surprising in production; a reminder is safer than a time bomb.

## Consequences
- Detector registration must declare `covered_classes`; a detector without it is treated as covering high-risk classes (safe default).
- "Guard-dependent storage" (what is kept when detection did not run) is not decided here: open question.
- Fail-open traffic is unscanned for the uncovered classes; the pilot report must quantify it from the events.

## Revisit when
Flag expiry; the share of fail-open requests exceeds an agreed threshold (proposed: 0.5% of requests); a new detector changes class coverage; pilot customer demands per-team fail-mode.
