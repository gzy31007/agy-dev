# Skill Evaluation & Debugging Protocol

Evaluate skills empirically instead of judging prose quality. Separate **routing accuracy** (did it load at the right time?) from **execution delta** (did loading it improve the result?).

## 1. Trigger Test Set
Run prompts without naming the skill explicitly. Start with 8–12 cases:

| Bucket | Count | Goal | Expected |
| :--- | :--- | :--- | :--- |
| **Direct positive** | 2–3 | Matches primary task wording | Trigger |
| **Indirect positive** | 2–3 | Paraphrases intent without obvious keywords | Trigger |
| **Near-miss negative** | 3–4 | Shares vocabulary with adjacent workflows | Do NOT trigger |
| **Unrelated negative** | 1–2 | Routine general request | Do NOT trigger |

## 2. Paired Task Comparison
Pick 3–5 real historical tasks (not toy examples). Run each task **without** the skill (baseline) and **with** the skill under the same model and tool setup.

| Task ID | Baseline Pass | With-Skill Pass | Tool Calls (Base → Skill) | Observed Failure / Regressions |
| :--- | :--- | :--- | :--- | :--- |
| T1 | Pass / Fail | Pass / Fail | e.g., 12 → 7 | Record exact missed invariant |

Keep a change only if it raises pass rate, removes high-severity variance, or cuts retry loops without hurting neighboring tasks.

## 3. Manual Evaluation Scaffold
For repeatable offline schema checks and optional on-demand live runs, use the `scripts/eval_runner.py` scaffold available in the `agy-dev` repository root (not present inside external project repositories; separate from routine `unittest` gates to avoid unintended daily model spend):

- Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval_runner.py --dry-run` to validate case manifests offline with zero model calls.
- Invoke live evaluation runs manually only when verifying major skill rewrites, routing changes, or base-model upgrades.

## 4. Trajectory Diagnosis
Inspect the tool-call trace, not just the final message:

| Trace Symptom | Likely Root Cause | Minimal Fix |
| :--- | :--- | :--- |
| Skill never loaded | `description` misses user vocabulary or reads like a slogan | Add concrete action/artifact terms from real prompts |
| Skill loaded on wrong task | Broad verbs or missing exclusion boundary | Narrow scope and add explicit `Do not use for` item |
| Reference file never read | Missing or vague branch condition in `SKILL.md` | Specify exact trigger event + relative path |
| Reference files always bulk-read | Core defaults buried outside `SKILL.md` | Inline the 80% default case; leave only exceptions in `references/` |
| Written constraint ignored | Instruction buried in bloated prose or conflicts with another rule | Cut unrelated lines, resolve conflicts, or enforce via `scripts/` |
| Repeated format/parse retries | Model asked to emulate rigid logic by hand | Extract a script with actionable error messages |
| With-skill worse than baseline | Over-specified choreography blocks adaptation or conflicts with repo reality | Raise freedom level, delete speculative edge cases, or split skill |

## 5. Post-Upgrade Pruning
When moving to a stronger base model, re-run the paired tasks with temporary deletions of workflow guardrails and step-by-step hints. Permanently remove any instruction whose deletion causes zero regression.
