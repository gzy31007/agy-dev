# ADR 002: Store Ephemeral Task Specs in AGY Session Artifacts

- Status: active for knowledge-work briefs; superseded for engineering specs by ADR 007 (read fallback preserved)
- Context: Multi-stage workflows hand off between planning, execution, and retro in fresh clean sessions (replacing `/compact` context compression) across local prototypes, non-Git folders, and external PR clones, while narrow terminal panes break long absolute paths.
- Decision: `/agy-dev:to-spec` writes specs to `<appData>/brain/<conversation-id>/spec.md` (`<slug>-spec.md` when a session already holds one) with a leading `<!-- agy-source-sessions: <uuid-list> -->` lineage marker and prints only `Spec: <8-char-code>` (or `<8-char-code>/<slug>`). `skills/swarm-run/scripts/resolve_spec.py` resolves short codes across AGY profiles; GitHub Issue export runs only on explicit user request after `gh auth status` and remote visibility verification.
- Consequences: Git trees stay clean during planning and build, narrow panes never wrap handoff tokens, and durable architectural decisions land in merge commit motivations, `DESIGN.md`, and `docs/adr/`.
