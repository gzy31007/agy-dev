# ADR 002: Store Ephemeral Task Specs in AGY Session Artifacts

- Status: active
- Context: Single-session tasks often run `/compact` between planning and `/agy-dev:swarm-run`, including local prototypes, non-Git folders, and external PR clones where creating repository files or GitHub issues adds friction.
- Decision: `/agy-dev:to-spec` writes specs to `<appData>/brain/<conversation-id>/spec.md` (`<slug>-spec.md` when a session already holds one) by default and prints `Spec: <absolute-path>`. GitHub Issue export runs only on explicit user request after `gh auth status` and remote visibility verification.
- Consequences: Git trees stay clean during planning and build. Durable architectural decisions land in merge commit motivations, `DESIGN.md`, and `docs/adr/`.
