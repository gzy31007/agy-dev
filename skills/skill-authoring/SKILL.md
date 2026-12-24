---
name: skill-authoring
description: "Designs, audits, and refactors agent skill packages (SKILL.md plus optional references, scripts, and assets) using minimal incremental guidance, progressive disclosure, deterministic validation, and baseline evals. Use when creating a new skill, extracting a completed workflow into a reusable skill, diagnosing missed or false triggers, or pruning a bloated skill (写 skill、新建或重构 SKILL.md、把工作流沉淀为 skill). Do not use for always-on repo instructions (AGENTS.md or CLAUDE.md), one-off prompts, end-user chatbot personas, or building MCP and tool servers."
---

# Skill Authoring

Encode only the **incremental procedural knowledge** the model lacks—private conventions, brittle ordering, deterministic scripts, gotchas, and verification checks. Omit anything a capable model already gets right unassisted.

## Mode Triage

- **Create from trajectory (preferred):** The user just finished a task in-session. Distill only the steps requiring corrections, retries, or undocumented context.
- **Create from scratch:** Gather only missing facts before drafting—target trigger requests, workspace conventions, single default tool/approach, high-risk side effects, and how success is verified.
- **Audit / Refactor:** Inspect the existing package and any failure logs first; cut noise and tighten triggers before adding new rules.

## Workflow

1. **Verify the boundary.** Route each concern to its native home:
   - Repeatable on-demand workflows belong in `SKILL.md`.
   - Always-on repository conventions belong in `AGENTS.md` / `CLAUDE.md`.
   - Dedicated read-only or single-responsibility subagent personas with minimal tool allowlists belong in plugin `agents/*.md`.
   - Pure API capabilities belong in tools or MCP servers.
2. **Classify invocation risk.** If executing the skill causes destructive or external side effects (production releases, database deletion, billing changes, external messaging), mark it for manual-only invocation (`disable-model-invocation: true` when supported by the target runtime) and note the confirmation step.
3. **Ground in real failures first.** Never invent a generic SOP from memory. When creating from scratch in an accessible workspace and execution is safe and cheap, test 2–3 representative requests without the skill first and target only observed gaps. If no baseline can be run yet, mark speculative rules as `TODO: verify against real run` and keep the draft minimal.
4. **Calibrate freedom per step.**
   - *Low tolerance (easy to break):* Fix the exact command order or move execution into `scripts/`.
   - *Medium tolerance (standard shape, variable inputs):* Give one default approach, default parameters, and an `assets/` template.
   - *High tolerance (open-ended judgment):* Provide objectives, review dimensions, and clear boundaries only; do not script every move.
5. **Assemble a flat, minimal package.** Start from `assets/skill-template.md`.
   - Keep `SKILL.md` under 500 lines (aim for 60–200 lines for single-task skills).
   - Create `references/`, `scripts/`, or `assets/` only when they hold real files; keep them one folder deep.
   - Write every companion link with forward slashes (`/`) and an explicit trigger condition (e.g., "Read `references/eval-protocol.md` only when designing tests or auditing regressions"), never a bare "see `references/`".
   - Move brittle parsing, formatting, or schema checks into zero-dependency scripts under `scripts/`. Make error output self-correcting: state what failed, the valid alternatives, and the concrete fix.
6. **Run the subtraction pass.** Remove any line where deleting it would not plausibly cause the model to fail:
   - Cut textbook explanations, generic library tutorials, and style platitudes.
   - Replace menus of equivalent tools with one default plus narrow exceptions.
   - Remove defensive clauses for hypothetical edge cases with no observed failure.
   - Deduplicate text already covered in `AGENTS.md`, `agents/*.md`, `references/`, or `scripts/`.
7. **Lint deterministically.** Run `python3 scripts/lint_skill.py <skill-dir>` and fix every `ERROR`; review each `WARN` and accept it only with a concrete reason.
8. **Deliver with verification hooks.** Report created/edited files, any assumptions made, and 2–3 concise prompts (positive + near-miss negative) the user can immediately use to test routing.

## On-Demand References

- Read `references/description-patterns.md` when drafting or tightening frontmatter `description`, or when fixing under-triggering and over-triggering.
- Read `references/eval-protocol.md` when running baseline comparisons, writing a trigger test matrix, debugging negative gain, or pruning a skill after a base-model upgrade.

## Gotchas

- **Do not expand thin inputs into encyclopedia docs.** Broad, self-generated skills regularly underperform no-skill baselines by crowding attention with generic advice.
- **Split multi-purpose mega-skills.** If a draft bundles more than 3 unrelated sub-workflows or requires incompatible constraints, propose splitting it into separate skills instead of hiding sprawl inside `references/`.
- **Avoid legacy anti-drift scaffolding.** Do not add rigid turn-counting reminders, forced verbatim checklist repetition, or artificial step locks intended for older models.
- **Quote YAML strings containing punctuation.** Unquoted colons (`: `) inside `description` break strict YAML frontmatter loaders.
- **Check runtime portability.** Only `name` and `description` are universally portable across major harnesses. Confirm the host runtime before relying on vendor-specific frontmatter keys.
- **Never fix ignored rules with ALL-CAPS or exclamation marks.** If the model skips an instruction in trace logs, cut surrounding clutter, tighten the trigger condition, or enforce the rule in `scripts/`.
- **Keep domain terms out of general cores.** When a skill serves multiple domains, isolate domain-specific probes and checklists inside `references/` with explicit semantic trigger conditions.
