---
name: replace-with-kebab-case
description: "Performs <concrete action> on <specific input> to produce <output>. Use when <trigger scenarios and domain keywords>. Do not use for <closest excluded adjacent tasks>."
# Optional (only where supported by target runtime for destructive/external actions):
# disable-model-invocation: true
---

# Replace With Title

## Workflow
1. Identify required inputs from the user request or workspace (state defaults where safe).
2. Execute the core task using the team's single default convention.
3. Run `scripts/<validator>.py <target>` and fix any reported issues before finishing.
4. Format the response using `assets/<template>.md`.

## On-Demand References
- Read `references/<detail>.md` only when <explicit branch condition>.

## Gotchas
- <Private trap, deprecated API, join key rule, or recurring correction observed in real runs.>
