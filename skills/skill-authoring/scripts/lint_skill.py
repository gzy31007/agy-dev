#!/usr/bin/env python3
"""Lightweight structural linter for SKILL.md agent skill packages (stdlib only).

Usage:
    python3 scripts/lint_skill.py <path-to-skill-dir>
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ALLOWED_DIRS = {"references", "scripts", "assets"}
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
REF_RE = re.compile(r"(?:references|scripts|assets)/[A-Za-z0-9._/<>*+-]+")
WIN_REF_RE = re.compile(r"(?:references|scripts|assets)\\[^\s`'\"\)\]]+")
ABS_PATH_RE = re.compile(
    r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|[A-Za-z]:\\[A-Za-z0-9._\\-]+)"
)
PERSON_RE = re.compile(r"^(?:i|we|you)\b", re.IGNORECASE)

TRIGGER_HINTS = ("use when", "when ", "trigger", "当", "用于", "触发")
EXCLUSION_HINTS = (
    "do not use",
    "don't use",
    "not for",
    "avoid when",
    "exclude",
    "不要用于",
    "不用于",
    "不适用",
    "勿用于",
    "排除",
)
HIGH_RISK_TERMS = (
    "rm -rf",
    "drop table",
    "git push --force",
    "kubectl apply",
    "terraform apply",
    "删库",
    "转账",
    "扣款",
)


def parse_frontmatter(
    lines: list[str],
) -> tuple[dict[str, str] | None, int, list[str]]:
    errors: list[str] = []
    if not lines or lines[0].strip() != "---":
        return (
            None,
            0,
            [
                "Missing opening YAML frontmatter '---' on line 1. "
                "Fix: Add a '---' block containing 'name' and 'description' at the top of SKILL.md."
            ],
        )

    end_idx = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == "---"),
        None,
    )
    if end_idx is None:
        return (
            None,
            0,
            [
                "Missing closing YAML frontmatter '---'. "
                "Fix: Terminate frontmatter with a standalone '---' line."
            ],
        )

    data: dict[str, str] = {}
    i = 1
    while i < end_idx:
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if ":" not in raw or raw[0].isspace():
            errors.append(
                f"Line {i + 1}: Unexpected YAML syntax '{stripped}'. "
                "Fix: Use top-level 'key: value' entries or indent multiline blocks."
            )
            i += 1
            continue

        key, raw_val = raw.split(":", 1)
        key = key.strip()
        val = raw_val.strip()

        if val in {">", "|", ">-", "|-"}:
            block: list[str] = []
            i += 1
            while i < end_idx and (
                lines[i].startswith((" ", "\t")) or not lines[i].strip()
            ):
                if lines[i].strip():
                    block.append(lines[i].strip())
                i += 1
            joiner = "\n" if val.startswith("|") else " "
            data[key] = joiner.join(block)
            continue

        if val == "":
            nested: list[str] = []
            i += 1
            while i < end_idx and (
                lines[i].startswith((" ", "\t")) or not lines[i].strip()
            ):
                if lines[i].strip():
                    nested.append(lines[i].strip())
                i += 1
            data[key] = "\n".join(nested)
            continue

        is_quoted = len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}
        if not is_quoted and ": " in val:
            errors.append(
                f"Line {i + 1}: Unquoted ': ' in '{key}' breaks strict YAML loaders. "
                "Fix: Wrap the full value in double quotes."
            )
        if is_quoted:
            val = val[1:-1]
        data[key] = val
        i += 1

    return data, end_idx + 1, errors


def is_ignored(rel_parts: tuple[str, ...]) -> bool:
    return any(part.startswith(".") or part == "__pycache__" for part in rel_parts)


def lint_skill(skill_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not skill_dir.is_dir():
        return [f"Directory not found: {skill_dir}. Fix: Pass a valid skill directory path."], []

    top_entries = {p.name: p for p in skill_dir.iterdir()}
    if "SKILL.md" not in top_entries:
        ci_match = next((n for n in top_entries if n.lower() == "skill.md"), None)
        if ci_match:
            errors.append(
                f"Found '{ci_match}' instead of exact 'SKILL.md'. "
                "Fix: Rename the file to uppercase 'SKILL.md' for Linux loader compatibility."
            )
        else:
            errors.append(
                "Missing 'SKILL.md' at skill root. Fix: Create 'SKILL.md' in the directory root."
            )
        return errors, warnings

    skill_file = skill_dir / "SKILL.md"
    try:
        text = skill_file.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"SKILL.md is not valid UTF-8 ({exc}). Fix: Re-save SKILL.md using UTF-8 encoding."], []

    lines = text.splitlines()
    if len(lines) > 500:
        errors.append(
            f"SKILL.md has {len(lines)} lines (limit: 500). "
            "Fix: Move branch details into references/ or split into smaller skills."
        )
    elif len(lines) > 250:
        warnings.append(
            f"SKILL.md has {len(lines)} lines (recommended target: 60-200). "
            "Fix: Run a subtraction pass or extract detailed tables to references/."
        )

    fm, body_start, fm_errors = parse_frontmatter(lines)
    errors.extend(fm_errors)
    if fm is not None:
        name = fm.get("name", "").strip()
        if not name:
            errors.append("Missing required frontmatter key 'name'. Fix: Add a kebab-case 'name'.")
        else:
            if not NAME_RE.match(name) or len(name) > 64:
                errors.append(
                    f"Invalid skill name '{name}'. "
                    "Fix: Use lowercase ASCII letters, digits, and single hyphens (max 64 chars)."
                )
            if name != skill_dir.name:
                warnings.append(
                    f"Frontmatter name '{name}' differs from folder name '{skill_dir.name}'. "
                    f"Fix: Rename the folder to '{name}' or update the frontmatter key to match."
                )

        desc = fm.get("description", "").strip()
        if not desc:
            errors.append(
                "Missing required frontmatter key 'description'. "
                "Fix: Add a routing contract describing what it does, when to use it, and exclusions."
            )
        else:
            if len(desc) < 40:
                warnings.append(
                    f"Description is too short ({len(desc)} chars) to route reliably. "
                    "Fix: Specify concrete artifacts, trigger scenarios, and exclusions."
                )
            if len(desc) > 1024:
                warnings.append(
                    f"Description is {len(desc)} chars (exceeds common 1024-char limit). "
                    "Fix: Tighten wording to keep routing metadata compact."
                )
            desc_lower = desc.lower()
            if PERSON_RE.match(desc) or "this skill helps you" in desc_lower:
                warnings.append(
                    "Description uses first/second-person phrasing. "
                    "Fix: Rewrite in third person (e.g., 'Generates...', 'Audits...')."
                )
            if not any(h in desc_lower for h in TRIGGER_HINTS):
                warnings.append(
                    "Description lacks explicit trigger cues. "
                    "Fix: Add a 'Use when ...' (or '用于/当...') clause with user intent keywords."
                )
            if not any(h in desc_lower for h in EXCLUSION_HINTS):
                warnings.append(
                    "Description lacks negative routing boundaries. "
                    "Fix: Add a 'Do not use for ...' (or '不要用于...') clause for adjacent tasks."
                )

    existing_files: set[str] = set()
    files_by_dir: dict[str, list[str]] = {d: [] for d in ALLOWED_DIRS}

    for name, entry in top_entries.items():
        if name.startswith(".") or name == "__pycache__":
            continue
        if entry.is_dir():
            if name not in ALLOWED_DIRS:
                warnings.append(
                    f"Unexpected subdirectory '{name}/'. "
                    f"Fix: Consolidate files into {', '.join(sorted(ALLOWED_DIRS))} or flatten."
                )
            dir_files = []
            for child in entry.rglob("*"):
                rel = child.relative_to(skill_dir)
                if is_ignored(rel.parts) or child.is_dir():
                    continue
                rel_posix = rel.as_posix()
                dir_files.append(rel_posix)
                existing_files.add(rel_posix)
                if name in files_by_dir:
                    files_by_dir[name].append(rel_posix)
                if len(rel.parts) > 2:
                    errors.append(
                        f"Nested file exceeds depth limit: '{rel_posix}'. "
                        f"Fix: Move directly under '{name}/' so all resources stay one folder deep."
                    )
            if name in ALLOWED_DIRS and not dir_files:
                warnings.append(
                    f"Empty directory '{name}/'. Fix: Remove it until it holds an actual file."
                )

    body = "\n".join(lines[body_start:])
    for match in sorted(set(WIN_REF_RE.findall(body))):
        errors.append(
            f"Backslash path '{match}' fails on POSIX systems. "
            f"Fix: Replace with '{match.replace(chr(92), '/')}'."
        )
    for match in sorted(set(ABS_PATH_RE.findall(body))):
        errors.append(
            f"Hardcoded machine path '{match}'. "
            "Fix: Replace with a path relative to the skill or repository root."
        )

    referenced: set[str] = set()
    for raw_ref in REF_RE.findall(body):
        rel_ref = raw_ref.rstrip(".,;:")
        if rel_ref.endswith("/") or any(ch in rel_ref for ch in "<>*"):
            continue
        referenced.add(rel_ref)
        if rel_ref not in existing_files:
            top_dir = rel_ref.split("/", 1)[0]
            available = ", ".join(sorted(files_by_dir.get(top_dir, []))) or "none"
            errors.append(
                f"Broken reference '{rel_ref}' in SKILL.md. "
                f"Fix: Create the file or point to an existing one (available in {top_dir}/: {available})."
            )

    for rel_file in sorted(existing_files):
        top_dir = rel_file.split("/", 1)[0]
        if top_dir in ALLOWED_DIRS and rel_file.count("/") == 1 and rel_file not in referenced:
            warnings.append(
                f"Unreferenced file '{rel_file}'. "
                "Fix: Add a conditional read/run pointer in SKILL.md or delete the unused file."
            )

    body_lower = body.lower()
    has_manual_flag = fm is not None and "disable-model-invocation" in fm
    matched_risks = [term for term in HIGH_RISK_TERMS if term in body_lower]
    if matched_risks and not has_manual_flag:
        warnings.append(
            f"Detected high-risk terms ({', '.join(matched_risks)}) without 'disable-model-invocation'. "
            "Fix: Add 'disable-model-invocation: true' if the host runtime supports manual-only guards."
        )

    return errors, warnings


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python3 scripts/lint_skill.py <path-to-skill-dir>", file=sys.stderr)
        return 2

    skill_dir = Path(sys.argv[1]).resolve()
    errors, warnings = lint_skill(skill_dir)
    for msg in errors:
        print(f"[ERROR] {msg}")
    for msg in warnings:
        print(f"[WARN]  {msg}")

    status = "FAIL" if errors else "PASS"
    print(f"{status}: {len(errors)} error(s), {len(warnings)} warning(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
