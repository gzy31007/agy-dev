# ADR 001: Keep agy-dev Stateless Without a .loop/ State Machine

- Status: partially superseded by ADR 005 (stateless and zero-global-rules principle retained)
- Context: Native AGY sessions coordinate via `/swarm` boards, Git branches, and session artifacts. Carrying a `.loop/` state directory and global plugin `rules/` adds ceremony and cross-project noise.
- Decision: Keep `agy-dev` stateless without a `.loop/` directory and store workspace contributor guidelines under `.agents/rules/` so `agy plugin install` exports zero global rules (`components.rules == 0`). For the v1.0 skill roster (8 skills), built-in `agents/`, and dual-engine architecture, see `docs/adr/005-dual-engine-universal-core.md`.
- Consequences: The plugin stays free of global rule injection and external state machines, while v1.0 extends beyond pure skills via least-privilege `agents/` and dynamic `run_workflow` (ADR 005).
