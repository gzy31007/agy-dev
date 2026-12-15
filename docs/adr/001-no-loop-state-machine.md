# ADR 001: Keep agy-dev Stateless Without a .loop/ State Machine

- Status: active
- Context: Native AGY sessions coordinate via `/swarm` boards, Git branches, and session artifacts. Carrying a `.loop/` state directory and global plugin `rules/` adds ceremony and cross-project noise.
- Decision: Keep `agy-dev` focused on 9 on-demand skills (`grilling`, `to-spec`, `create-verification`, `debug-fix`, `swarm-run`, `swarm-ship`, `swarm-retro`, `skill-authoring`, `swarm-migrate`). Store workspace contributor guidelines under `.agents/rules/` so `agy plugin install` exports zero global rules (`components.rules == 0`).
- Consequences: Skills stay lean, self-contained for the full planning-to-retro loop, and composable with external `loop-ui-audit`. Projects needing multi-tool JSON state machines stay on standalone `devloop` until explicitly migrated.
