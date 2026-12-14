# Description Routing Patterns

The host agent chooses whether to load a skill using only `name` and `description`. Treat `description` as a **routing contract**, not a marketing blurb.

## Formula
`[Third-person action verbs + concrete artifacts/outputs]. Use when [explicit user intents, triggers, or bilingual keywords]. Do not use for [closest confusing adjacent tasks].`

## Rules
- Write in third person (`Generates...`, `Audits...`). Avoid `I help...` or `This skill lets you...`.
- Name concrete inputs and outputs (`merged PRs`, `git tags`, `SQL funnel query`, `JSON Schema`).
- Include 2–4 near-miss exclusions to stop false triggers against neighboring skills.
- For bilingual teams, append concise alternate-language phrasing users actually type.
- Wrap the full value in double quotes when it contains `: `, `#`, parentheses, or mixed scripts.
- Stay concise (roughly 120–500 characters; hard ceiling in many loaders is 1024 characters).

## Rewrites

| Archetype | Weak | Strong |
| :--- | :--- | :--- |
| **Workflow / Release** | Helps write release notes. | "Generates customer-facing release notes from merged PRs between two git tags. Use when drafting changelogs, version announcements, or release summaries. Do not use for incident postmortems or git commit messages." |
| **Data Query** | Assists with SQL analytics queries. | "Builds PostgreSQL funnel and retention queries against canonical product events. Use when measuring activation, conversion drop-offs, or weekly cohorts. Do not use for billing reconciliation or infrastructure latency logs." |
| **Scaffolding** | Creates backend services quickly. | "Scaffolds internal Go HTTP microservices matching repository layout, logging, and health-check conventions. Use when initializing a new service or adding a top-level API domain. Do not use for editing existing endpoints or frontend apps." |
| **Review / Audit** | Reviews pull requests for quality. | "Audits database migration files for lock hazards, backfill safety, and rollback gaps. Use when reviewing schema diffs or Alembic/Prisma migrations. Do not use for general application code review or query tuning." |

## Tuning Loop
- **Under-triggering (missed when needed):** Add the exact verbs, file extensions, error terms, and domain synonyms found in failed user prompts. Do not broaden with vague words like `tasks`, `data`, or `helper`.
- **Over-triggering (fired on unrelated prompts):** Narrow the opening noun phrase and add the misfired task directly to the `Do not use for` clause.
