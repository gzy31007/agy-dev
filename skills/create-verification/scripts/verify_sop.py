#!/usr/bin/env python3
"""Stdlib-only repository prober and VERIFICATION.md validator for create-verification."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

NORM_FILES = (
    "DESIGN.md",
    "CODING_STANDARDS.md",
    "GLOSSARY.md",
    "AGENTS.md",
)

REQUIRED_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("startup_and_env", ("启动", "环境", "startup", "setup", "environment")),
    ("mechanical_gates", ("门禁", "构建", "测试", "校验", "gate", "checks", "test")),
    ("smoke_paths", ("冒烟", "核心", "路径", "交互", "视觉", "smoke", "flow", "e2e")),
    ("invariants", ("不变量", "高风险", "回归", "invariant", "risk", "regression")),
    ("exemptions", ("豁免", "排除", "exempt", "exclusion", "out of scope")),
)

PLACEHOLDER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("todo_marker", re.compile(r"\b(?:TODO|TBD|FIXME)\b")),
    ("cn_placeholder", re.compile(r"(?:待补充|替换为本仓库|不变量示例|豁免示例)")),
    ("angle_placeholder", re.compile(r"<(?:命令|路径|填写[^>]*|command|path|your-[^>]+)>", re.IGNORECASE)),
    ("mustache_placeholder", re.compile(r"\{\{[^}]+\}\}")),
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("token_prefix", re.compile("(" + "ghp" + "_|" + "gho" + "_|" + "github" + "_pat_|" + "sk-[A-Za-z0-9]{16,})")),
    ("unix_home_path", re.compile(r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+)")),
    ("windows_user_path", re.compile(r"[A-Za-z]:" + r"\\Users\\", re.IGNORECASE)),
    ("email_address", re.compile(r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com)[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
)


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None


def _read_text_clean(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    return text, has_bom


def _extract_headings(text: str) -> list[str]:
    headings: list[str] = []
    in_code = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if not in_code and s.startswith("## "):
            headings.append(s[3:].strip())
    return headings


def _detect_surfaces_and_commands(cwd: Path) -> tuple[list[str], list[dict[str, str]]]:
    surfaces: set[str] = set()
    commands: list[dict[str, str]] = []

    pkg_json = cwd / "package.json"
    if pkg_json.is_file():
        text, _ = _read_text_clean(pkg_json)
        try:
            pkg = json.loads(text)
        except json.JSONDecodeError:
            pkg = {}
        scripts = pkg.get("scripts") if isinstance(pkg, dict) else {}
        deps = {}
        if isinstance(pkg, dict):
            for key in ("dependencies", "devDependencies"):
                val = pkg.get(key)
                if isinstance(val, dict):
                    deps.update(val)
        dep_names = {k.lower() for k in deps}
        if dep_names & {"react", "vue", "svelte", "next", "nuxt", "vite", "astro", "three", "@playwright/test"}:
            surfaces.add("web")
        if dep_names & {"express", "fastify", "koa", "hono", "@nestjs/core"}:
            surfaces.add("api")
        if isinstance(pkg, dict) and pkg.get("bin"):
            surfaces.add("cli")
        if isinstance(scripts, dict):
            for key in ("dev", "start", "build", "test", "lint", "typecheck", "check"):
                if key in scripts:
                    commands.append({"source": "package.json", "name": key, "command": f"npm run {key}"})

    if (cwd / "pyproject.toml").is_file() or (cwd / "setup.py").is_file():
        surfaces.add("python")
        if (cwd / "tests").is_dir():
            commands.append({"source": "tests/", "name": "unittest", "command": "python -m unittest discover -s tests -v"})

    if (cwd / "Cargo.toml").is_file():
        surfaces.add("rust")
        commands.append({"source": "Cargo.toml", "name": "test", "command": "cargo test"})

    if (cwd / "go.mod").is_file():
        surfaces.add("go")
        commands.append({"source": "go.mod", "name": "test", "command": "go test ./..."})

    if (cwd / "Makefile").is_file():
        text, _ = _read_text_clean(cwd / "Makefile")
        for target in ("test", "build", "lint", "check"):
            if re.search(rf"^{target}\s*:", text, re.MULTILINE):
                commands.append({"source": "Makefile", "name": target, "command": f"make {target}"})

    if (cwd / "plugin.json").is_file():
        surfaces.add("plugin")
        if (cwd / "scripts" / "validate_plugin.py").is_file():
            commands.append({"source": "scripts/validate_plugin.py", "name": "validate_plugin", "command": "python scripts/validate_plugin.py"})
        if (cwd / "tests").is_dir() and not any(c["name"] == "unittest" for c in commands):
            commands.append({"source": "tests/", "name": "unittest", "command": "python -m unittest discover -s tests -v"})

    if not surfaces:
        surfaces.add("generic")

    return sorted(surfaces), commands


def probe_repo(cwd: Path) -> tuple[int, dict]:
    if not cwd.exists() or not cwd.is_dir():
        return 2, {
            "status": "INVALID_CWD",
            "cwd": str(cwd),
            "fix": "Pass an existing directory path via --cwd.",
        }

    git_check = _run_git(cwd, "rev-parse", "--is-inside-work-tree")
    is_git = bool(git_check and git_check.returncode == 0 and git_check.stdout.strip() == "true")
    branch = ""
    dirty_files: list[str] = []
    remotes: list[str] = []
    excluded_in_git_info = False

    if is_git:
        br = _run_git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
        branch = br.stdout.strip() if br and br.returncode == 0 else ""
        st = _run_git(cwd, "status", "--porcelain")
        if st and st.returncode == 0:
            dirty_files = [line for line in st.stdout.splitlines() if line.strip()]
        rm = _run_git(cwd, "remote")
        if rm and rm.returncode == 0:
            remotes = [r.strip() for r in rm.stdout.splitlines() if r.strip()]
        gd = _run_git(cwd, "rev-parse", "--git-dir")
        if gd and gd.returncode == 0:
            git_dir = Path(gd.stdout.strip())
            if not git_dir.is_absolute():
                git_dir = (cwd / git_dir).resolve()
            exclude_file = git_dir / "info" / "exclude"
            if exclude_file.is_file():
                ex_text, _ = _read_text_clean(exclude_file)
                excluded_in_git_info = any(
                    line.strip() in {"VERIFICATION.md", "/VERIFICATION.md"}
                    for line in ex_text.splitlines()
                )

    ver_path = cwd / "VERIFICATION.md"
    existing_ver: dict = {"exists": False, "path": "VERIFICATION.md", "excluded_in_git_info": excluded_in_git_info}
    if ver_path.is_file():
        v_text, has_bom = _read_text_clean(ver_path)
        existing_ver.update({
            "exists": True,
            "line_count": len(v_text.splitlines()),
            "has_bom": has_bom,
            "headings": _extract_headings(v_text),
        })

    norm_files = [name for name in NORM_FILES if (cwd / name).is_file()]
    if (cwd / "docs" / "adr").is_dir():
        norm_files.append("docs/adr/")
    if (cwd / ".agents" / "rules").is_dir():
        norm_files.append(".agents/rules/")

    surfaces, commands = _detect_surfaces_and_commands(cwd)
    suspected_external = "upstream" in remotes

    return 0, {
        "status": "READY",
        "mode": "refresh" if existing_ver["exists"] else "create",
        "cwd": str(cwd),
        "git": {
            "is_repo": is_git,
            "branch": branch,
            "dirty": bool(dirty_files),
            "dirty_count": len(dirty_files),
            "dirty_sample": dirty_files[:10],
            "remotes": remotes,
            "suspected_external": suspected_external,
        },
        "verification_doc": existing_ver,
        "existing_norms": norm_files,
        "surfaces": surfaces,
        "candidate_commands": commands,
    }


def check_verification_file(file_path: Path) -> tuple[int, dict]:
    if not file_path.is_file():
        return 2, {
            "status": "FAILED",
            "file": str(file_path),
            "issues": [
                {
                    "code": "FILE_NOT_FOUND",
                    "line": 0,
                    "message": f"Verification file not found: {file_path}",
                    "fix": "Create VERIFICATION.md first or pass the exact file path via --file.",
                }
            ],
        }

    issues: list[dict] = []
    raw = file_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        issues.append({
            "code": "UTF8_BOM",
            "line": 1,
            "message": "File starts with UTF-8 BOM.",
            "fix": "Re-save the file as UTF-8 without BOM.",
        })
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return 2, {
            "status": "FAILED",
            "file": str(file_path),
            "issues": [
                {
                    "code": "INVALID_UTF8",
                    "line": 0,
                    "message": f"Invalid UTF-8 content: {exc}",
                    "fix": "Save VERIFICATION.md using UTF-8 encoding.",
                }
            ],
        }

    lines = text.splitlines()
    headings = _extract_headings(text)
    lower_headings = [h.lower() for h in headings]

    for sec_key, keywords in REQUIRED_SECTIONS:
        if not any(any(kw in h for kw in keywords) for h in lower_headings):
            issues.append({
                "code": "MISSING_SECTION",
                "line": 0,
                "message": f"Missing required section '{sec_key}' (expected heading matching {', '.join(keywords[:3])}).",
                "fix": f"Add a level-2 heading (## ...) covering '{sec_key}'.",
            })

    for lineno, line in enumerate(lines, 1):
        for label, pat in PLACEHOLDER_PATTERNS:
            if pat.search(line):
                issues.append({
                    "code": "PLACEHOLDER_REMAINING",
                    "line": lineno,
                    "message": f"Unresolved template placeholder ({label}) on line {lineno}.",
                    "fix": "Replace template placeholders with verified project-specific content or remove unused lines.",
                })
        for label, pat in SECRET_PATTERNS:
            for match in pat.finditer(line):
                if label == "email_address" and line[max(0, match.start() - 1):match.start()] == "@":
                    continue
                issues.append({
                    "code": "SECRET_OR_LOCAL_PATH",
                    "line": lineno,
                    "message": f"Detected sensitive token or local path ({label}) on line {lineno}.",
                    "fix": "Remove secrets, personal emails, and machine-specific absolute paths.",
                })

    status = "PASSED" if not issues else "FAILED"
    return (0 if not issues else 2), {
        "status": status,
        "file": str(file_path),
        "line_count": len(lines),
        "headings": headings,
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe repo and validate VERIFICATION.md.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_probe = sub.add_parser("probe", help="Read-only probe of target repository.")
    p_probe.add_argument("--cwd", default=".", help="Target repository directory.")

    p_check = sub.add_parser("check", help="Validate generated VERIFICATION.md.")
    p_check.add_argument("--file", required=True, help="Path to VERIFICATION.md.")

    args = parser.parse_args(argv)
    if args.cmd == "probe":
        code, payload = probe_repo(Path(args.cwd).resolve())
    else:
        code, payload = check_verification_file(Path(args.file).resolve())
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
