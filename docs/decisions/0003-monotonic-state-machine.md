---
status: active
---

# 0003 — Monotonic state machine

## Decision

- Status moves only through the shared state machine.

## Constraints

- Use nextRequirementStatus, or transitionRequirementStatus when a stage is supplied.
- On FAILED, leave BACKLOG. With no stage, leave DEPLOYED and READY_FOR_LOCAL.

## Do Not

- No status-policy migration. Uppercase smokeTestStatus: PENDING, PASSED, FAILED, SKIPPED. Lowercase deployStatus: deploying, live, failed.