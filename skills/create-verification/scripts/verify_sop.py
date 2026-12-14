#!/usr/bin/env python3
"""Stdlib-only repository prober and VERIFICATION.md validator for create-verification."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

NORM_FILES = (
    "DESIGN.md",
    "CODING_STANDARDS.md",
    "GLOSSARY.md",
    "AGENTS.md",
)

MECHANICAL_GATE_KEYWORDS: tuple[str, ...] = ("门禁", "构建", "测试", "校验", "gate", "checks", "test")

REQUIRED_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mechanical_gates", MECHANICAL_GATE_KEYWORDS),
    ("smoke_paths", ("冒烟", "核心", "路径", "交互", "视觉", "smoke", "flow", "e2e")),
    ("invariants", ("不变量", "高风险", "回归", "invariant", "risk", "regression")),
)

OPTIONAL_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("startup_and_env", ("启动", "环境", "startup", "setup", "environment")),
    ("exemptions", ("豁免", "排除", "exempt", "exclusion", "out of scope")),
)

ALWAYS_PLACEHOLDER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("todo_marker", re.compile(r"\b(?:TODO|TBD|FIXME)\b")),
    ("cn_placeholder", re.compile(r"(?:待补充|替换为本仓库|不变量示例|豁免示例)")),
    ("strict_angle_placeholder", re.compile(r"<(?:填写[^>]*|your-[^>]+)>", re.IGNORECASE)),
    ("mustache_placeholder", re.compile(r"\{\{[^}]+\}\}")),
)

PROSE_PLACEHOLDER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("angle_placeholder", re.compile(r"<(?:命令|路径|command|path)>", re.IGNORECASE)),
)

INLINE_CODE_RE = re.compile(r"``(?:(?!``)[^\n])+``|`[^`\n]+`")
FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})")
GATE_COMMENT_RE = re.compile(r"^(?:#|//|::|rem\b)", re.IGNORECASE)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("token_prefix", re.compile("(" + "ghp" + "_|" + "gho" + "_|" + "github" + "_pat_|" + "sk-[A-Za-z0-9]{16,})")),
    ("unix_home_path", re.compile(r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|/root/[A-Za-z0-9._-]+)")),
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


def _is_fence_close(stripped: str, fence_char: str, fence_len: int) -> bool:
    return len(stripped) >= fence_len and set(stripped) == {fence_char}


def _matches_section(heading: str, keywords: tuple[str, ...]) -> bool:
    low = heading.lower()
    return any(kw in low for kw in keywords)


def _extract_headings(text: str) -> list[str]:
    headings: list[str] = []
    in_code = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        s = line.strip()
        if not in_code:
            m = FENCE_OPEN_RE.match(s)
            if m:
                in_code = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                continue
            if s.startswith("## "):
                headings.append(s[3:].strip())
        elif _is_fence_close(s, fence_char, fence_len):
            in_code = False
    return headings


def _detect_python_interpreters() -> tuple[str, list[str]]:
    available = [name for name in ("python3", "python") if shutil.which(name)]
    preferred = "python3" if "python3" in available else ("python" if "python" in available else "python3")
    return preferred, available


def _detect_js_package_manager(cwd: Path) -> str:
    if (cwd / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (cwd / "yarn.lock").is_file():
        return "yarn"
    if (cwd / "bun.lock").is_file() or (cwd / "bun.lockb").is_file():
        return "bun"
    return "npm"


def _detect_surfaces_and_commands(cwd: Path) -> tuple[list[str], list[dict[str, str]], dict[str, object]]:
    surfaces: set[str] = set()
    commands: list[dict[str, str]] = []
    preferred_py, available_py = _detect_python_interpreters()
    js_pm: str | None = None
    has_uv = (cwd / "uv.lock").is_file()

    pkg_json = cwd / "package.json"
    if pkg_json.is_file():
        js_pm = _detect_js_package_manager(cwd)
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
                    commands.append({"source": "package.json", "name": key, "command": f"{js_pm} run {key}"})

    pyproject = cwd / "pyproject.toml"
    has_python_marker = any(
        (cwd / marker).is_file()
        for marker in ("pyproject.toml", "setup.py", "requirements.txt", "pytest.ini", "uv.lock")
    )
    if has_python_marker:
        surfaces.add("python")
        pyproj_text = _read_text_clean(pyproject)[0] if pyproject.is_file() else ""
        has_pytest = (
            (cwd / "pytest.ini").is_file()
            or (cwd / "conftest.py").is_file()
            or bool(re.search(r"\[tool\.pytest(?:\.ini_options)?\]|(?<![A-Za-z0-9_-])pytest(?![A-Za-z0-9_-])", pyproj_text, re.IGNORECASE))
        )
        has_ruff = (
            (cwd / "ruff.toml").is_file()
            or (cwd / ".ruff.toml").is_file()
            or bool(re.search(r"\[tool\.ruff(?:\.[^\]]+)?\]|(?<![A-Za-z0-9_-])ruff(?![A-Za-z0-9_-])", pyproj_text, re.IGNORECASE))
        )
        if has_pytest:
            src = "uv.lock" if has_uv else ("pytest.ini" if (cwd / "pytest.ini").is_file() else "pyproject.toml")
            cmd = "uv run pytest" if has_uv else f"{preferred_py} -m pytest"
            commands.append({"source": src, "name": "pytest", "command": cmd})
        if has_ruff:
            src = "uv.lock" if has_uv else ("ruff.toml" if (cwd / "ruff.toml").is_file() else "pyproject.toml")
            cmd = "uv run ruff check ." if has_uv else "ruff check ."
            commands.append({"source": src, "name": "ruff", "command": cmd})
        if (cwd / "tests").is_dir() and not has_pytest:
            cmd = "uv run python -m unittest discover -s tests -v" if has_uv else f"{preferred_py} -m unittest discover -s tests -v"
            commands.append({"source": "tests/", "name": "unittest", "command": cmd})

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
            commands.append({
                "source": "scripts/validate_plugin.py",
                "name": "validate_plugin",
                "command": f"{preferred_py} scripts/validate_plugin.py",
            })
        if (cwd / "tests").is_dir() and not any(c["name"] in {"unittest", "pytest"} for c in commands):
            commands.append({
                "source": "tests/",
                "name": "unittest",
                "command": f"{preferred_py} -m unittest discover -s tests -v",
            })

    if not surfaces:
        surfaces.add("generic")

    tooling: dict[str, object] = {
        "python_interpreters": available_py,
        "preferred_python": preferred_py,
        "js_package_manager": js_pm,
        "uv": has_uv,
    }
    return sorted(surfaces), commands, tooling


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

    surfaces, commands, tooling = _detect_surfaces_and_commands(cwd)
    suspected_external = ("upstream" in remotes) or excluded_in_git_info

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
        "tooling": tooling,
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

    def _check_gate_block(block_start: int, block_lines: list[str]) -> None:
        has_command = any(
            stripped and not GATE_COMMENT_RE.match(stripped)
            for stripped in (ln.strip() for ln in block_lines)
        )
        if not has_command:
            issues.append({
                "code": "EMPTY_GATE_CODE_BLOCK",
                "line": block_start,
                "message": f"Mechanical gates code block at line {block_start} has no executable command.",
                "fix": "Replace comments or empty block with at least one verified runnable command, or remove the empty block.",
            })

    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_start = 0
    fence_lines: list[str] = []
    fence_in_gates = False
    current_in_gates = False

    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        is_fence_line = False
        if not in_fence:
            m = FENCE_OPEN_RE.match(stripped)
            if m:
                in_fence = True
                is_fence_line = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                fence_start = lineno
                fence_lines = []
                fence_in_gates = current_in_gates
            elif stripped.startswith("## "):
                current_in_gates = _matches_section(stripped[3:].strip(), MECHANICAL_GATE_KEYWORDS)
        else:
            if _is_fence_close(stripped, fence_char, fence_len):
                if fence_in_gates:
                    _check_gate_block(fence_start, fence_lines)
                in_fence = False
                is_fence_line = True
            else:
                fence_lines.append(line)

        for label, pat in ALWAYS_PLACEHOLDER_PATTERNS:
            if pat.search(line):
                issues.append({
                    "code": "PLACEHOLDER_REMAINING",
                    "line": lineno,
                    "message": f"Unresolved template placeholder ({label}) on line {lineno}.",
                    "fix": "Replace template placeholders with verified project-specific content or remove unused lines.",
                })
        if not in_fence and not is_fence_line:
            prose_line = INLINE_CODE_RE.sub("", line)
            for label, pat in PROSE_PLACEHOLDER_PATTERNS:
                if pat.search(prose_line):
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

    if in_fence and fence_in_gates:
        _check_gate_block(fence_start, fence_lines)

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
