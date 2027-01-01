#!/usr/bin/env python3
"""Validate agy-dev plugin metadata, skills, agents, phrasing rules, and AGY strict schema."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

from lint_skill import NAME_RE, lint_skill

REPO_ROOT = Path(__file__).resolve().parent.parent
BANNED_PHRASES = ("不是", "不能", "不把", "不等于", "不能看作")
STYLE_BANNED = ("不再", "原先", "旧版", "已废弃", "实测", "已经", "口径", "红线", "踩坑")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
INLINE_CODE_RE = re.compile(r"`[^`]+`")
SECRET_PATTERNS = (
    ("token_prefix", re.compile("(" + "ghp" + "_|" + "gho" + "_|" + "github" + "_pat_|" + "sk-[A-Za-z0-9]{16,})")),
    ("windows_user_path", re.compile(r"[A-Za-z]:" + r"\\Users\\", re.IGNORECASE)),
    ("sandbox_local_path", re.compile(r"D:\\OpenMaus" + "Bot", re.IGNORECASE)),
    ("email_address", re.compile(r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com)[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
)
REQUIRED_MANIFEST_KEYS = ("name", "version", "description", "repository", "license")
REQUIRED_AGENTS = ("agy-scout", "agy-code-reviewer", "agy-doc-reviewer", "agy-retro-reader")
FORBIDDEN_AGENT_KEYS = ("model", "color")
READONLY_WRITE_TOOLS = ("edit_file", "write_file")
AGENT_FORBIDDEN_TOOLS: dict[str, tuple[str, ...]] = {
    "agy-scout": ("edit_file", "write_file", "run_command"),
    "agy-code-reviewer": ("edit_file", "write_file"),
    "agy-doc-reviewer": ("edit_file", "write_file", "run_command"),
    "agy-retro-reader": ("edit_file", "write_file", "run_command", "search_web"),
}
EXPECTED_REPO_SKILLS = 9
EXPECTED_REPO_AGENTS = 4
AGENT_MAX_BODY_CHARS = 1100
AGENT_MAX_LIST_ITEM_CHARS = 160
SKILL_MAX_BODY_CHARS = 4200
REF_MAX_BODY_CHARS = 4000
SKILL_MAX_LIST_ITEM_CHARS = 200
LIST_ITEM_START_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
FORBIDDEN_ROOT_PATHS = (
    "hooks.json",
    "AGENTS.md",
    ".agents/skills",
    "rules",
)


def _strip_frontmatter_lines(lines: list[str]) -> tuple[list[str], int]:
    """Return (body_lines, line_offset) after stripping a leading YAML frontmatter block."""
    if not lines or lines[0].strip() != "---":
        return lines, 0
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end_idx is None:
        return lines, 0
    return lines[end_idx + 1 :], end_idx + 1


def _measure_prompt_budget(path: Path) -> tuple[int, list[tuple[int, int]]]:
    """Return (body_chars_without_frontmatter, [(start_lineno, item_char_len), ...]).

    Tables and fenced code blocks count toward total body_chars.
    Non-table, non-code list items accumulate wrapped continuation lines without resetting.
    """
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    body_lines, offset = _strip_frontmatter_lines(lines)
    body_text = "\n".join(body_lines).strip()
    body_chars = len(body_text)

    items: list[tuple[int, int]] = []
    in_code = False
    cur_start: int | None = None
    cur_parts: list[str] = []

    def _flush() -> None:
        nonlocal cur_start, cur_parts
        if cur_start is not None and cur_parts:
            items.append((cur_start, len(" ".join(cur_parts))))
        cur_start = None
        cur_parts = []

    for idx, line in enumerate(body_lines, 1):
        lineno = idx + offset
        stripped = line.strip()
        if stripped.startswith("```"):
            _flush()
            in_code = not in_code
            continue
        if in_code:
            continue
        if not stripped or stripped.startswith(("#", "|", ">")) or stripped == "---":
            _flush()
            continue
        if LIST_ITEM_START_RE.match(line):
            _flush()
            cur_start = lineno
            cur_parts = [stripped]
            continue
        if cur_start is not None:
            cur_parts.append(stripped)
    _flush()
    return body_chars, items


def _check_prompt_budget(
    path: Path,
    rel: str,
    max_body_chars: int,
    max_list_item_chars: int,
) -> list[str]:
    hits: list[str] = []
    body_chars, items = _measure_prompt_budget(path)
    if body_chars > max_body_chars:
        hits.append(f"{rel}: body_budget_exceeded ({body_chars} > {max_body_chars} chars)")
    for lineno, item_len in items:
        if item_len > max_list_item_chars:
            hits.append(f"{rel}:{lineno}: list_item_budget_exceeded ({item_len} > {max_list_item_chars} chars)")
    return hits


def compute_prompt_budgets(root: Path) -> dict[str, object]:
    """Compute prompt character budgets and skill + reference combined load totals."""
    agents: dict[str, int] = {}
    skills: dict[str, int] = {}
    references: dict[str, int] = {}
    combined_loads: list[dict[str, object]] = []

    agents_dir = root / "agents"
    if agents_dir.is_dir():
        for path in sorted(p for p in agents_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"):
            rel = path.relative_to(root).as_posix()
            agents[rel], _ = _measure_prompt_budget(path)

    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for sdir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
            skill_md = sdir / "SKILL.md"
            if not skill_md.is_file():
                continue
            s_rel = skill_md.relative_to(root).as_posix()
            s_chars, _ = _measure_prompt_budget(skill_md)
            skills[s_rel] = s_chars
            refs_dir = sdir / "references"
            if refs_dir.is_dir():
                for ref_md in sorted(p for p in refs_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"):
                    r_rel = ref_md.relative_to(root).as_posix()
                    r_chars, _ = _measure_prompt_budget(ref_md)
                    references[r_rel] = r_chars
                    combined_loads.append(
                        {
                            "skill": s_rel,
                            "reference": r_rel,
                            "skill_chars": s_chars,
                            "reference_chars": r_chars,
                            "combined_chars": s_chars + r_chars,
                        }
                    )

    return {
        "limits": {
            "agent_body_chars": AGENT_MAX_BODY_CHARS,
            "agent_list_item_chars": AGENT_MAX_LIST_ITEM_CHARS,
            "skill_body_chars": SKILL_MAX_BODY_CHARS,
            "reference_body_chars": REF_MAX_BODY_CHARS,
            "skill_list_item_chars": SKILL_MAX_LIST_ITEM_CHARS,
        },
        "agents": agents,
        "skills": skills,
        "references": references,
        "combined_loads": combined_loads,
    }


def _check_paragraphs(lines: list[str], rel: str, offset: int = 0) -> list[str]:
    in_code, run_lines, hits = False, 0, []
    num_prefixes = tuple(f"{n}." for n in range(1, 10))
    for idx, line in enumerate(lines, 1):
        lineno = idx + offset
        s = line.strip()
        if s.startswith("```"):
            in_code, run_lines = not in_code, 0
            continue
        if in_code or not s or s.startswith(("#", "|", "-", ">")) or s.startswith(num_prefixes):
            run_lines = 0
            continue
        run_lines += 1
        if run_lines == 5:
            hits.append(f"{rel}:{lineno}: paragraph exceeds 4 lines")
    return hits


def _scan_secrets(path: Path, rel: str) -> list[str]:
    hits: list[str] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        for label, pat in SECRET_PATTERNS:
            for m in pat.finditer(line):
                if label == "email_address" and line[max(0, m.start() - 1) : m.start()] == "@":
                    continue
                hits.append(f"{rel}:{lineno}: secret_or_local_path({label})")
    return hits


def _scan_markdown_rules(path: Path, rel: str, check_style: bool) -> list[str]:
    hits: list[str] = []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    in_code = False
    for lineno, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_code = not in_code
        for phrase in BANNED_PHRASES:
            if phrase in line:
                hits.append(f"{rel}:{lineno}: banned_phrase")
        if check_style:
            for word in STYLE_BANNED:
                if word in line:
                    hits.append(f"{rel}:{lineno}: style_word")
            if EMOJI_RE.search(line):
                hits.append(f"{rel}:{lineno}: emoji")
            if not in_code and "）**" in INLINE_CODE_RE.sub("", line):
                hits.append(f"{rel}:{lineno}: cjk_paren_before_bold_close (move ） outside **)")
        if (rel.startswith("skills/") or rel.startswith("agents/")) and "/compact" in line.lower():
            hits.append(f"{rel}:{lineno}: forbidden_compact_command (use fresh session handoff instead)")
    if check_style:
        body_lines, offset = _strip_frontmatter_lines(lines)
        hits.extend(_check_paragraphs(body_lines, rel, offset=offset))
    return hits


def _parse_agent_frontmatter(path: Path) -> tuple[dict[str, object] | None, dict[str, str], list[str]]:
    """Parse agent YAML frontmatter supporting inline and block lists and booleans."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return None, {}, ["missing opening YAML frontmatter '---' on line 1"]
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end_idx is None:
        return None, {}, ["missing closing YAML frontmatter '---'"]

    parsed: dict[str, object] = {}
    raw_vals: dict[str, str] = {}
    errors: list[str] = []
    i = 1
    while i < end_idx:
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if ":" not in raw or raw[0].isspace():
            errors.append(f"line {i + 1}: unexpected YAML syntax '{stripped}'")
            i += 1
            continue
        key, val_part = raw.split(":", 1)
        key = key.strip()
        val = val_part.strip()
        raw_vals[key] = val

        if val == "":
            items: list[str] = []
            i += 1
            while i < end_idx and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                sub = lines[i].strip()
                if sub and sub.startswith("-"):
                    item = sub[1:].strip().strip("\"'")
                    if item:
                        items.append(item)
                elif sub:
                    errors.append(f"line {i + 1}: unsupported nested YAML under '{key}': '{sub}'")
                i += 1
            parsed[key] = items
            continue

        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [part.strip().strip("\"'") for part in inner.split(",") if part.strip().strip("\"'")] if inner else []
            parsed[key] = items
            i += 1
            continue

        low = val.lower()
        if low in ("true", "false"):
            parsed[key] = low == "true"
        elif len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            parsed[key] = val[1:-1]
        else:
            parsed[key] = val
        i += 1
    return parsed, raw_vals, errors


def _validate_agents(root: Path) -> tuple[list[Path], list[str]]:
    """Validate agents/*.md frontmatter schema and least-privilege tool whitelists."""
    errors: list[str] = []
    agents_dir = root / "agents"
    if not agents_dir.is_dir():
        return [], ["missing agents/ directory"]

    agent_files = sorted(p for p in agents_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md")
    if not agent_files:
        return [], ["no agent definitions found under agents/"]

    found_names = {p.stem for p in agent_files}
    for req in REQUIRED_AGENTS:
        if req not in found_names:
            errors.append(f"agents/ missing required agent '{req}.md'")

    for path in agent_files:
        rel = path.relative_to(root).as_posix()
        fm, raw_vals, parse_errs = _parse_agent_frontmatter(path)
        errors.extend(f"{rel}: {err}" for err in parse_errs)
        if fm is None:
            continue

        for forbidden_key in FORBIDDEN_AGENT_KEYS:
            if forbidden_key in fm:
                errors.append(f"{rel}: forbidden frontmatter key '{forbidden_key}'")

        name = fm.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{rel}: missing required frontmatter key 'name'")
        else:
            if not NAME_RE.match(name) or len(name) > 64:
                errors.append(f"{rel}: invalid kebab-case name '{name}'")
            if name != path.stem:
                errors.append(f"{rel}: frontmatter name '{name}' does not match filename stem '{path.stem}'")

        desc = fm.get("description")
        raw_desc = raw_vals.get("description", "")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"{rel}: missing required frontmatter key 'description'")
        elif not (len(raw_desc) >= 2 and raw_desc.startswith('"') and raw_desc.endswith('"')):
            errors.append(f"{rel}: description must be a single-line double-quoted string")

        if fm.get("subagent") is not True:
            errors.append(f"{rel}: frontmatter must set 'subagent: true'")
        if fm.get("mainAgent") is not False:
            errors.append(f"{rel}: frontmatter must set 'mainAgent: false'")

        tools = fm.get("tools")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) and t.strip() for t in tools):
            errors.append(f"{rel}: frontmatter 'tools' must be a non-empty list")
            continue

        tool_set = set(tools)
        forbidden_tools = AGENT_FORBIDDEN_TOOLS.get(path.stem, READONLY_WRITE_TOOLS)
        for bad_tool in sorted(tool_set.intersection(forbidden_tools)):
            errors.append(f"{rel}: forbidden tool '{bad_tool}' in least-privilege whitelist")
        if path.stem != "agy-code-reviewer" and "run_command" in tool_set and "run_command" not in forbidden_tools:
            errors.append(f"{rel}: forbidden tool 'run_command' for non-code-reviewer agent")

    return agent_files, errors


def validate_repo(root: Path, skip_agy: bool = False) -> list[str]:
    """Run all plugin checks on root and return list of error messages."""
    errors: list[str] = []
    manifest_path = root / "plugin.json"
    if not manifest_path.is_file():
        return ["missing plugin.json at repository root"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"invalid plugin.json: {exc}"]
    for key in REQUIRED_MANIFEST_KEYS:
        if not str(manifest.get(key) or "").strip():
            errors.append(f"plugin.json missing non-empty '{key}'")

    gitattr = root / ".gitattributes"
    if not gitattr.is_file() or "eol=lf" not in gitattr.read_text(encoding="utf-8", errors="replace"):
        errors.append("missing .gitattributes with eol=lf normalization")

    for forbidden in FORBIDDEN_ROOT_PATHS:
        if (root / forbidden).exists():
            errors.append(f"forbidden path exists at plugin root: '{forbidden}'")

    skills_dir = root / "skills"
    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.is_dir() else []
    if not skill_dirs:
        errors.append("no skill directories found under skills/")

    agent_files, agent_errors = _validate_agents(root)
    errors.extend(agent_errors)

    if root.resolve() == REPO_ROOT.resolve():
        if len(skill_dirs) != EXPECTED_REPO_SKILLS:
            errors.append(f"expected {EXPECTED_REPO_SKILLS} skills in repository, got {len(skill_dirs)}")
        if len(agent_files) != EXPECTED_REPO_AGENTS:
            errors.append(f"expected {EXPECTED_REPO_AGENTS} agents in repository, got {len(agent_files)}")

    readme_path = root / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8", errors="replace") if readme_path.is_file() else ""
    if not readme_text:
        errors.append("missing README.md")

    root_lint = root / "scripts" / "lint_skill.py"
    skill_lint = root / "skills" / "skill-authoring" / "scripts" / "lint_skill.py"
    if root_lint.is_file() and skill_lint.is_file():
        if root_lint.read_bytes() != skill_lint.read_bytes():
            errors.append(
                "scripts/lint_skill.py and skills/skill-authoring/scripts/lint_skill.py must be byte-identical"
            )
    elif root.resolve() == REPO_ROOT.resolve():
        errors.append("missing scripts/lint_skill.py or skills/skill-authoring/scripts/lint_skill.py")

    grilling_qc = root / "skills" / "grilling" / "references" / "question-craft.md"
    spec_grill_qc = root / "skills" / "spec-grill" / "references" / "question-craft.md"
    if grilling_qc.is_file() and spec_grill_qc.is_file():
        if grilling_qc.read_bytes() != spec_grill_qc.read_bytes():
            errors.append(
                "skills/grilling/references/question-craft.md and skills/spec-grill/references/question-craft.md must be byte-identical"
            )
    elif grilling_qc.is_file() or spec_grill_qc.is_file() or root.resolve() == REPO_ROOT.resolve():
        errors.append(
            "missing skills/grilling/references/question-craft.md or skills/spec-grill/references/question-craft.md"
        )

    for sdir in skill_dirs:
        if sdir.name not in readme_text:
            errors.append(f"README.md missing skill entry '{sdir.name}'")
        lint_errs, lint_warns = lint_skill(sdir)
        errors.extend(f"{sdir.name}: [ERROR] {msg}" for msg in lint_errs)
        errors.extend(f"{sdir.name}: [WARN] {msg}" for msg in lint_warns)
        skill_md = sdir / "SKILL.md"
        if skill_md.is_file():
            errors.extend(
                _check_prompt_budget(
                    skill_md,
                    skill_md.relative_to(root).as_posix(),
                    SKILL_MAX_BODY_CHARS,
                    SKILL_MAX_LIST_ITEM_CHARS,
                )
            )
        refs_dir = sdir / "references"
        if refs_dir.is_dir():
            for ref_md in sorted(p for p in refs_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"):
                errors.extend(
                    _check_prompt_budget(
                        ref_md,
                        ref_md.relative_to(root).as_posix(),
                        REF_MAX_BODY_CHARS,
                        SKILL_MAX_LIST_ITEM_CHARS,
                    )
                )

    for agent_file in agent_files:
        if agent_file.stem not in readme_text:
            errors.append(f"README.md missing agent entry '{agent_file.stem}'")
        errors.extend(
            _check_prompt_budget(
                agent_file,
                agent_file.relative_to(root).as_posix(),
                AGENT_MAX_BODY_CHARS,
                AGENT_MAX_LIST_ITEM_CHARS,
            )
        )

    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if not path.is_file() or ".git" in rel_parts or "__pycache__" in rel_parts:
            continue
        rel = path.relative_to(root).as_posix()
        errors.extend(_scan_secrets(path, rel))
        if path.suffix.lower() == ".md":
            check_style = rel == "README.md" or rel.startswith("skills/") or rel.startswith("agents/")
            errors.extend(_scan_markdown_rules(path, rel, check_style=check_style))

    agy_bin = None if skip_agy else shutil.which("agy")
    if agy_bin:
        proc = subprocess.run(
            [agy_bin, "plugin", "validate", "--strict", "--json", str(root)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            errors.append(f"agy plugin validate --strict failed (exit {proc.returncode}): {proc.stdout.strip()} {proc.stderr.strip()}")
        else:
            try:
                data = json.loads(proc.stdout)
                components = data.get("components", {})
                if components.get("rules", 0) != 0:
                    errors.append(f"agy plugin validate expected components.rules == 0, got {components}")
                if components.get("hooks", 0) != 0:
                    errors.append(f"agy plugin validate expected components.hooks == 0, got {components}")
                if components.get("skills") != len(skill_dirs):
                    errors.append(f"agy plugin validate expected components.skills == {len(skill_dirs)}, got {components}")
                if components.get("agents") != len(agent_files):
                    errors.append(f"agy plugin validate expected components.agents == {len(agent_files)}, got {components}")
            except json.JSONDecodeError as exc:
                errors.append(f"agy plugin validate invalid JSON output: {exc}")
    return errors


def main() -> int:
    """CLI entrypoint for validating agy-dev plugin."""
    ap = argparse.ArgumentParser(description="Validate agy-dev plugin package.")
    ap.add_argument("--root", default=str(REPO_ROOT), help="Plugin repository root.")
    ap.add_argument("--skip-agy", action="store_true", help="Skip agy plugin validate CLI check.")
    ap.add_argument("--report-budgets", action="store_true", help="Print JSON prompt budget and combined-load report.")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    errors = validate_repo(root, skip_agy=args.skip_agy)
    budgets = compute_prompt_budgets(root)
    if args.report_budgets:
        print(json.dumps(budgets, ensure_ascii=False, indent=2))
    for err in errors:
        print(f"[FAIL] {err}")
    if errors:
        print(f"FAILED: {len(errors)} issue(s).")
        return 1
    max_combined = max((int(item["combined_chars"]) for item in budgets["combined_loads"]), default=0)
    print(f"PASSED: validated {root.name} (max skill+lens load: {max_combined} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
