#!/usr/bin/env python3
"""Validate agy-dev plugin metadata, skill formatting, phrasing rules, and AGY strict schema."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from lint_skill import lint_skill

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


def _check_paragraphs(lines: list[str], rel: str) -> list[str]:
    in_code, run_lines, hits = False, 0, []
    num_prefixes = tuple(f"{n}." for n in range(1, 10))
    for lineno, line in enumerate(lines, 1):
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
                if label == "email_address" and line[max(0, m.start() - 1):m.start()] == "@":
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
    if check_style:
        hits.extend(_check_paragraphs(lines, rel))
    return hits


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

    skills_dir = root / "skills"
    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.is_dir() else []
    if not skill_dirs:
        errors.append("no skill directories found under skills/")

    readme_path = root / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8", errors="replace") if readme_path.is_file() else ""
    if not readme_text:
        errors.append("missing README.md")

    for sdir in skill_dirs:
        if sdir.name not in readme_text:
            errors.append(f"README.md missing skill entry '{sdir.name}'")
        lint_errs, lint_warns = lint_skill(sdir)
        errors.extend(f"{sdir.name}: [ERROR] {msg}" for msg in lint_errs)
        errors.extend(f"{sdir.name}: [WARN] {msg}" for msg in lint_warns)

    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if not path.is_file() or ".git" in rel_parts or "__pycache__" in rel_parts:
            continue
        rel = path.relative_to(root).as_posix()
        errors.extend(_scan_secrets(path, rel))
        if path.suffix.lower() == ".md":
            check_style = rel == "README.md" or rel.startswith("skills/")
            errors.extend(_scan_markdown_rules(path, rel, check_style=check_style))

    agy_bin = None if skip_agy else shutil.which("agy")
    if agy_bin:
        proc = subprocess.run([agy_bin, "plugin", "validate", "--strict", "--json", str(root)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            errors.append(f"agy plugin validate --strict failed (exit {proc.returncode}): {proc.stdout.strip()} {proc.stderr.strip()}")
        else:
            try:
                data = json.loads(proc.stdout)
                if data.get("components", {}).get("rules", 0) != 0:
                    errors.append(f"agy plugin validate expected components.rules == 0, got {data.get('components')}")
            except json.JSONDecodeError as exc:
                errors.append(f"agy plugin validate invalid JSON output: {exc}")
    return errors


def main() -> int:
    """CLI entrypoint for validating agy-dev plugin."""
    ap = argparse.ArgumentParser(description="Validate agy-dev plugin package.")
    ap.add_argument("--root", default=str(REPO_ROOT), help="Plugin repository root.")
    ap.add_argument("--skip-agy", action="store_true", help="Skip agy plugin validate CLI check.")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    errors = validate_repo(root, skip_agy=args.skip_agy)
    for err in errors:
        print(f"[FAIL] {err}")
    if errors:
        print(f"FAILED: {len(errors)} issue(s).")
        return 1
    print(f"PASSED: validated {root.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
