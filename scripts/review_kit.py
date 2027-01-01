#!/usr/bin/env python3
"""Deterministic 3-in-1 read-only review workbench (brief, check, audit-close).

Pure Python 3.10+ stdlib. Zero side effects inside target repositories.
Error or blocked states return exit code 2 with structured JSON including `fix`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_MAX_DIFF_LINES = 120
DEFAULT_MAX_FILE_BYTES = 8192
DEFAULT_MAX_TOTAL_BYTES = 32768
DEFAULT_WHOLE_READ_LIMIT = 800
DEFAULT_TIMEOUT_SEC = 60
DEFAULT_TAIL_LINES = 15
DEFAULT_MAX_INLINE_BYTES = 4096

IGNORED_NON_GIT_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        "target",
    }
)

# Tail failure detectors for positive checks (exit_code == 0).
# Zero-count summary lines like "0 failed", "0 errors", "FAILED=0" are explicitly excluded.
TAIL_ZERO_OK_RE = re.compile(
    r"\b(?:0\s+(?:failed|errors?|failures?)|(?:failed|errors?|failures?)\s*[:=]\s*0)\b",
    re.IGNORECASE,
)
TAIL_ERROR_PATTERNS = (
    re.compile(r"^\s*FAIL(?:\b|[:\s(])"),
    re.compile(r"\bFAILED\b"),
    re.compile(r"\bAssertionError\b"),
    re.compile(r"Traceback \(most recent call last\):"),
    re.compile(r"^\s*not ok\s+\d+"),
    re.compile(r"^\s*ERROR(?:\b|[:\s])"),
    re.compile(r"^\s*panic:"),
    re.compile(r"\b[1-9]\d*\s+(?:failed|errors?|failures?)\b", re.IGNORECASE),
    re.compile(r"\b(?:failed|errors?|failures?)\s*[:=]\s*[1-9]\d*\b", re.IGNORECASE),
)


def _fail(payload: dict[str, Any]) -> int:
    if "fix" not in payload or not str(payload["fix"]).strip():
        payload["fix"] = "Inspect the reported blockers or error message, resolve them, and re-run review_kit.py."
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _is_git_repo(cwd: Path) -> Path | None:
    proc = _run_git(cwd, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        return None
    top = proc.stdout.strip()
    return Path(top).resolve() if top else None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample[:8192]


def _file_stats(path: Path, whole_read_limit: int) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError:
        return {
            "exists": False,
            "size_bytes": 0,
            "total_lines": 0,
            "is_binary": False,
            "whole_read_recommended": False,
        }
    is_bin = _is_binary_bytes(raw)
    total_lines = 0 if is_bin else len(raw.decode("utf-8", errors="replace").splitlines())
    return {
        "exists": True,
        "size_bytes": len(raw),
        "total_lines": total_lines,
        "is_binary": is_bin,
        "whole_read_recommended": (not is_bin and total_lines <= whole_read_limit),
    }


def _detect_default_base(repo_root: Path, head_ref: str) -> str:
    for branch in ("main", "master"):
        chk = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        if chk.returncode == 0:
            mb = _run_git(repo_root, "merge-base", branch, head_ref)
            if mb.returncode == 0 and mb.stdout.strip():
                mb_sha = mb.stdout.strip()
                head_sha = _run_git(repo_root, "rev-parse", head_ref).stdout.strip()
                if mb_sha != head_sha:
                    return mb_sha
    parent = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"{head_ref}~1")
    if parent.returncode == 0 and parent.stdout.strip():
        return parent.stdout.strip()
    return head_ref


def _normalize_path_filters(paths: list[str] | None) -> list[str]:
    if not paths:
        return []
    out: list[str] = []
    for raw in paths:
        for part in raw.split(","):
            cleaned = part.strip().replace("\\", "/")
            if cleaned:
                out.append(cleaned)
    return out


def _matches_filters(rel_path: str, filters: list[str]) -> bool:
    if not filters:
        return True
    norm = rel_path.replace("\\", "/")
    for flt in filters:
        clean = flt.rstrip("/")
        if norm == clean or norm.startswith(clean + "/"):
            return True
    return False


def _git_show_old(
    repo_root: Path,
    base_sha: str,
    rel_path: str,
    start_line: int,
    end_line: int,
    max_bytes: int,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if start_line < 1 or end_line < start_line:
        return None, {
            "status": "ERROR",
            "code": "INVALID_LINE_RANGE",
            "error": f"Invalid line range {start_line}..{end_line}.",
            "fix": "Pass 1-based --start-line <= --end-line.",
        }
    proc = subprocess.run(
        ["git", "show", f"{base_sha}:{rel_path}"],
        cwd=str(repo_root),
        capture_output=True,
    )
    if proc.returncode != 0:
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        return None, {
            "status": "ERROR",
            "code": "OLD_FILE_NOT_FOUND",
            "error": f"Unable to read '{rel_path}' at baseline {base_sha[:12]}: {err_text}",
            "fix": "Verify --base SHA and target file path (for newly added files there is no old version).",
        }
    raw = proc.stdout
    if _is_binary_bytes(raw):
        return {
            "status": "OK",
            "mode": "show_old",
            "base_sha": base_sha,
            "path": rel_path,
            "is_binary": True,
            "size_bytes": len(raw),
            "content": "",
            "truncated": False,
        }, None

    text = raw.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    selected = all_lines[start_line - 1 : end_line]
    rendered = "\n".join(f"{start_line + idx}: {line}" for idx, line in enumerate(selected))
    rendered_bytes = rendered.encode("utf-8")
    truncated = end_line < len(all_lines)
    if len(rendered_bytes) > max_bytes:
        rendered = rendered_bytes[:max_bytes].decode("utf-8", errors="ignore") + "\n...[truncated by max-file-bytes]"
        truncated = True
    return {
        "status": "OK",
        "mode": "show_old",
        "base_sha": base_sha,
        "path": rel_path,
        "is_binary": False,
        "total_lines": len(all_lines),
        "start_line": start_line,
        "end_line": min(end_line, len(all_lines)),
        "truncated": truncated,
        "content": rendered,
    }, None


def run_brief(
    cwd: Path,
    base: str | None = None,
    head: str = "HEAD",
    prev_reviewed: str | None = None,
    paths: list[str] | None = None,
    max_diff_lines: int = DEFAULT_MAX_DIFF_LINES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    whole_read_limit: int = DEFAULT_WHOLE_READ_LIMIT,
    show_old: str | None = None,
    start_line: int = 1,
    end_line: int = 200,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not cwd.is_dir():
        return None, {
            "status": "ERROR",
            "code": "INVALID_CWD",
            "error": f"Directory does not exist: {cwd}",
            "fix": "Pass an existing directory for --cwd.",
        }

    filters = _normalize_path_filters(paths)
    repo_root = _is_git_repo(cwd)
    if repo_root is None:
        if show_old:
            return None, {
                "status": "ERROR",
                "code": "NOT_GIT_REPO",
                "error": "--show-old requires a Git repository.",
                "fix": "Inspect the file directly in non-Git directories.",
            }
        files_out: list[dict[str, Any]] = []
        hasher = hashlib.sha256()
        for path in sorted(cwd.rglob("*")):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(cwd).parts
            if any(part in IGNORED_NON_GIT_DIRS for part in rel_parts):
                continue
            rel = path.relative_to(cwd).as_posix()
            if not _matches_filters(rel, filters):
                continue
            digest = _sha256_file(path)
            stats = _file_stats(path, whole_read_limit)
            hasher.update(f"{rel}:{digest}\n".encode("utf-8"))
            files_out.append(
                {
                    "path": rel,
                    "sha256": digest,
                    "size_bytes": stats["size_bytes"],
                    "total_lines": stats["total_lines"],
                    "is_binary": stats["is_binary"],
                    "whole_read_recommended": stats["whole_read_recommended"],
                }
            )
        return {
            "status": "OK",
            "mode": "non_git",
            "cwd": str(cwd.resolve()),
            "manifest_sha256": hasher.hexdigest(),
            "file_count": len(files_out),
            "files": files_out,
        }, None

    head_proc = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}")
    if head_proc.returncode != 0:
        return None, {
            "status": "ERROR",
            "code": "INVALID_HEAD",
            "error": f"Unable to resolve head ref '{head}'.",
            "fix": "Verify --head points to an existing commit or branch.",
        }
    head_sha = head_proc.stdout.strip()

    is_incremental = False
    if prev_reviewed and prev_reviewed.strip():
        prev_ref = prev_reviewed.strip()
        prev_proc = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"{prev_ref}^{{commit}}")
        if prev_proc.returncode != 0:
            return None, {
                "status": "BASELINE_INVALID",
                "code": "BASELINE_INVALID",
                "error": f"Previous reviewed SHA '{prev_ref}' does not exist in Git history (possible history rewrite).",
                "fix": "Confirm the valid review baseline with the coordinator and re-run with an explicit --base SHA.",
            }
        prev_sha = prev_proc.stdout.strip()
        anc = _run_git(repo_root, "merge-base", "--is-ancestor", prev_sha, head_sha)
        if anc.returncode != 0:
            return None, {
                "status": "BASELINE_INVALID",
                "code": "BASELINE_INVALID",
                "error": f"Previous reviewed SHA '{prev_sha[:12]}' is not an ancestor of '{head_sha[:12]}' (branch rebased or rewritten).",
                "fix": "Confirm the valid comparison range and re-run with explicit --base <commit>.",
            }
        base_sha = prev_sha
        is_incremental = True
    elif base and base.strip():
        base_proc = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"{base.strip()}^{{commit}}")
        if base_proc.returncode != 0:
            return None, {
                "status": "BASELINE_INVALID",
                "code": "BASELINE_INVALID",
                "error": f"Base ref '{base}' could not be resolved as a commit.",
                "fix": "Pass a valid commit SHA or branch name to --base.",
            }
        base_sha = base_proc.stdout.strip()
    else:
        base_sha = _detect_default_base(repo_root, head_sha)

    if show_old:
        return _git_show_old(repo_root, base_sha, show_old.replace("\\", "/"), start_line, end_line, max_file_bytes)

    st_proc = _run_git(repo_root, "status", "--porcelain")
    dirty_entries = [ln for ln in st_proc.stdout.splitlines() if ln.strip()]

    pathspec = ["--", *filters] if filters else []
    ns_proc = _run_git(repo_root, "diff", "--name-status", "-M", f"{base_sha}..{head_sha}", *pathspec)
    num_proc = _run_git(repo_root, "diff", "--numstat", "-M", f"{base_sha}..{head_sha}", *pathspec)
    if ns_proc.returncode != 0 or num_proc.returncode != 0:
        return None, {
            "status": "ERROR",
            "code": "GIT_DIFF_FAILED",
            "error": (ns_proc.stderr or num_proc.stderr).strip(),
            "fix": "Verify --base, --head, and --paths arguments.",
        }

    numstat_map: dict[str, tuple[int, int, bool]] = {}
    for line in num_proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add_s, del_s = parts[0], parts[1]
        raw_path = parts[-1]
        if " => " in raw_path:
            # Handle rename format in numstat if any
            if "{" in raw_path and "}" in raw_path:
                prefix, rest = raw_path.split("{", 1)
                mid, suffix = rest.split("}", 1)
                _, new_part = mid.split(" => ", 1)
                raw_path = f"{prefix}{new_part}{suffix}".replace("//", "/")
            else:
                raw_path = raw_path.split(" => ", 1)[1]
        is_bin = add_s == "-" or del_s == "-"
        numstat_map[raw_path] = (0 if is_bin else int(add_s), 0 if is_bin else int(del_s), is_bin)

    files_list: list[dict[str, Any]] = []
    embedded_total_bytes = 0
    total_added = 0
    total_deleted = 0

    for line in ns_proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status_code = parts[0]
        kind = status_code[0]
        old_path = ""
        if kind in ("R", "C") and len(parts) >= 3:
            old_path, rel_path = parts[1], parts[2]
        else:
            rel_path = parts[1]

        added, deleted, is_bin = numstat_map.get(rel_path, (0, 0, False))
        total_added += added
        total_deleted += deleted
        changed_lines = added + deleted

        entry: dict[str, Any] = {
            "status": status_code,
            "path": rel_path,
            "added": added,
            "deleted": deleted,
            "changed_lines": changed_lines,
            "is_binary": is_bin,
        }
        if old_path:
            entry["old_path"] = old_path

        kit_abs = shlex.quote(str(Path(__file__).resolve()))
        cwd_q = shlex.quote(str(repo_root))
        if kind == "D":
            old_show = subprocess.run(
                ["git", "-c", "core.quotepath=false", "show", f"{base_sha}:{rel_path}"],
                cwd=str(repo_root),
                capture_output=True,
            )
            old_lines = 0
            if old_show.returncode == 0 and not _is_binary_bytes(old_show.stdout):
                old_lines = len(old_show.stdout.decode("utf-8", errors="replace").splitlines())
            entry["total_lines"] = 0
            entry["old_lines"] = old_lines
            entry["whole_read_recommended"] = False
            inspect_old_candidate = (
                f"PYTHONDONTWRITEBYTECODE=1 python3 {kit_abs} brief "
                f"--cwd {cwd_q} --base {base_sha[:12]} --show-old {shlex.quote(rel_path)} --start-line 1 --end-line 200"
            )
        else:
            stats = _file_stats(repo_root / rel_path, whole_read_limit)
            entry["total_lines"] = stats["total_lines"]
            entry["size_bytes"] = stats["size_bytes"]
            entry["is_binary"] = is_bin or stats["is_binary"]
            entry["whole_read_recommended"] = stats["whole_read_recommended"]
            inspect_old_candidate = ""
            if kind != "A":
                old_ref_path = old_path or rel_path
                inspect_old_candidate = (
                    f"PYTHONDONTWRITEBYTECODE=1 python3 {kit_abs} brief "
                    f"--cwd {cwd_q} --base {base_sha[:12]} --show-old {shlex.quote(old_ref_path)} --start-line 1 --end-line 200"
                )

        if entry["is_binary"]:
            entry["diff_omitted_reason"] = "binary_file"
            if inspect_old_candidate:
                entry["inspect_old_cmd"] = inspect_old_candidate
        elif changed_lines > max_diff_lines:
            entry["diff_omitted_reason"] = "exceeds_max_diff_lines"
            if inspect_old_candidate:
                entry["inspect_old_cmd"] = inspect_old_candidate
        else:
            d_proc = _run_git(repo_root, "diff", "-U2", f"{base_sha}..{head_sha}", "--", rel_path)
            diff_text = d_proc.stdout
            diff_bytes = len(diff_text.encode("utf-8"))
            entry["diff_bytes"] = diff_bytes
            if diff_bytes > max_file_bytes:
                entry["diff_omitted_reason"] = "exceeds_max_file_bytes"
                if inspect_old_candidate:
                    entry["inspect_old_cmd"] = inspect_old_candidate
            elif embedded_total_bytes + diff_bytes > max_total_bytes:
                entry["diff_omitted_reason"] = "exceeds_max_total_bytes"
                if inspect_old_candidate:
                    entry["inspect_old_cmd"] = inspect_old_candidate
            else:
                entry["compact_diff"] = diff_text
                embedded_total_bytes += diff_bytes
                # Always keep inspect_old_cmd on deleted files so reviewers can inspect full old content when needed
                if kind == "D":
                    entry["inspect_old_cmd"] = inspect_old_candidate

        files_list.append(entry)

    return {
        "status": "OK",
        "mode": "git",
        "repo_root": str(repo_root),
        "base_sha": base_sha,
        "head_sha": head_sha,
        "is_incremental": is_incremental,
        "worktree_clean": len(dirty_entries) == 0,
        "dirty_entries": dirty_entries,
        "path_filters": filters,
        "limits": {
            "max_diff_lines": max_diff_lines,
            "max_file_bytes": max_file_bytes,
            "max_total_bytes": max_total_bytes,
            "whole_read_limit": whole_read_limit,
        },
        "summary": {
            "files_changed": len(files_list),
            "total_added": total_added,
            "total_deleted": total_deleted,
            "embedded_diff_bytes": embedded_total_bytes,
        },
        "files": files_list,
    }, None


def _snapshot_worktree(cwd: Path, repo_root: Path | None) -> dict[str, str]:
    snap: dict[str, str] = {}
    if repo_root is not None:
        st = _run_git(repo_root, "status", "--porcelain", "-uall")
        snap["__git_status__"] = st.stdout
        diff_wt = subprocess.run(["git", "diff", "HEAD"], cwd=str(repo_root), capture_output=True)
        snap["__git_diff_sha__"] = _sha256_bytes(diff_wt.stdout)
        # Also fingerprint untracked files so edits to untracked files are detected.
        untracked = _run_git(repo_root, "ls-files", "--others", "--exclude-standard")
        for rel in sorted(ln.strip() for ln in untracked.stdout.splitlines() if ln.strip()):
            p = repo_root / rel
            if p.is_file():
                snap[f"untracked:{rel}"] = _sha256_file(p)
        return snap

    for path in sorted(cwd.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(cwd).parts
        if any(part in IGNORED_NON_GIT_DIRS for part in rel_parts):
            continue
        rel = path.relative_to(cwd).as_posix()
        snap[rel] = _sha256_file(path)
    return snap


def _diff_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    drifts: list[str] = []
    all_keys = sorted(set(before) | set(after))
    for key in all_keys:
        if key not in before:
            drifts.append(f"added: {key}")
        elif key not in after:
            drifts.append(f"deleted: {key}")
        elif before[key] != after[key]:
            if key == "__git_status__":
                b_set = set(before[key].splitlines())
                a_set = set(after[key].splitlines())
                for item in sorted(a_set - b_set):
                    drifts.append(f"worktree_new_status: {item}")
                for item in sorted(b_set - a_set):
                    drifts.append(f"worktree_cleared_status: {item}")
            else:
                drifts.append(f"modified: {key}")
    return drifts


def _detect_tail_errors(tail_lines: list[str], extra_patterns: list[str] | None = None) -> list[str]:
    hits: list[str] = []
    patterns = list(TAIL_ERROR_PATTERNS)
    for raw in extra_patterns or []:
        patterns.append(re.compile(raw))
    for line in tail_lines:
        cleaned = TAIL_ZERO_OK_RE.sub("", line)
        for pat in patterns:
            if pat.search(cleaned):
                hits.append(line)
                break
    return hits


def _write_external_log(content: str, idx: int) -> str:
    log_dir = Path(tempfile.gettempdir()) / "agy-review-kit-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = log_dir / f"check-{stamp}-{os.getpid()}-{idx}.log"
    log_path.write_text(content, encoding="utf-8")
    return str(log_path)


def run_check(
    cwd: Path,
    commands: list[dict[str, Any]],
    *,
    allowlist: set[str] | None = None,
    discover_only: bool = False,
    default_timeout: int = DEFAULT_TIMEOUT_SEC,
    tail_lines_count: int = DEFAULT_TAIL_LINES,
    max_inline_bytes: int = DEFAULT_MAX_INLINE_BYTES,
    no_bytecode: bool = True,
) -> tuple[dict[str, Any], int]:
    if not cwd.is_dir():
        return {
            "status": "FAIL",
            "code": "INVALID_CWD",
            "error": f"Directory does not exist: {cwd}",
            "fix": "Pass an existing directory for --cwd.",
        }, 2
    if not commands:
        return {
            "status": "FAIL",
            "code": "NO_COMMANDS",
            "error": "No commands supplied to review_kit.py check.",
            "fix": "Pass --cmd or --spec-file / --spec-json with at least one explicitly confirmed project check.",
        }, 2

    repo_root = _is_git_repo(cwd)
    snap_before = _snapshot_worktree(cwd, repo_root)
    results: list[dict[str, Any]] = []
    any_failed = False
    env = os.environ.copy()
    if no_bytecode:
        env["PYTHONDONTWRITEBYTECODE"] = "1"

    for idx, spec in enumerate(commands, 1):
        name = str(spec.get("name") or f"check-{idx}")
        cmd_val = spec.get("command")
        if isinstance(cmd_val, list):
            cmd_display = " ".join(str(x) for x in cmd_val)
            use_shell = False
            exec_arg: Any = [str(x) for x in cmd_val]
        else:
            cmd_display = str(cmd_val or "").strip()
            use_shell = True
            exec_arg = cmd_display

        if not cmd_display:
            any_failed = True
            results.append(
                {
                    "name": name,
                    "command": "",
                    "status": "INCOMPLETE",
                    "exit_code": None,
                    "duration_ms": 0,
                    "reason": "empty_command",
                    "tail_lines": [],
                    "summary_line": "",
                }
            )
            continue

        if discover_only or (allowlist is not None and cmd_display not in allowlist):
            any_failed = True
            results.append(
                {
                    "name": name,
                    "command": cmd_display,
                    "status": "UNVERIFIED",
                    "exit_code": None,
                    "duration_ms": 0,
                    "reason": "discover_only" if discover_only else "command_not_in_project_allowlist",
                    "tail_lines": [],
                    "summary_line": "",
                }
            )
            continue

        timeout_sec = int(spec.get("timeout_sec") or default_timeout)
        expect_exit = spec.get("expect_exit", 0)
        expect_contains = [str(x) for x in (spec.get("expect_contains") or []) if str(x)]
        allow_silent = bool(spec.get("allow_silent", False))
        extra_tail_pats = [str(x) for x in (spec.get("fail_tail_patterns") or []) if str(x)]
        is_negative = expect_exit == "nonzero" or (isinstance(expect_exit, int) and expect_exit != 0)

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                exec_arg,
                cwd=str(cwd),
                shell=use_shell,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            combined = proc.stdout + (("\n" + proc.stderr) if proc.stderr else "")
            combined_bytes = len(combined.encode("utf-8"))
            non_empty_lines = [ln for ln in combined.splitlines() if ln.strip()]
            tail = non_empty_lines[-tail_lines_count:]
            summary_line = tail[-1] if tail else ""

            log_path = ""
            if combined_bytes > max_inline_bytes:
                log_path = _write_external_log(combined, idx)

            status = "PASS"
            reasons: list[str] = []

            if is_negative:
                if expect_exit == "nonzero":
                    if proc.returncode == 0:
                        status = "FAIL"
                        reasons.append("expected_nonzero_exit_got_0")
                else:
                    if proc.returncode != int(expect_exit):
                        status = "FAIL"
                        reasons.append(f"expected_exit_{expect_exit}_got_{proc.returncode}")
                if not expect_contains:
                    status = "FAIL"
                    reasons.append("negative_case_missing_expect_contains")
                else:
                    missing = [kw for kw in expect_contains if kw not in combined]
                    if missing:
                        status = "FAIL"
                        reasons.append(f"missing_expected_rejection_reason:{','.join(missing)}")
            else:
                if proc.returncode != 0:
                    status = "FAIL"
                    reasons.append(f"nonzero_exit_{proc.returncode}")
                if not non_empty_lines and not allow_silent:
                    status = "FAIL"
                    reasons.append("missing_summary_output")
                tail_hits = _detect_tail_errors(tail, extra_tail_pats)
                if tail_hits:
                    status = "FAIL"
                    reasons.append("tail_error_detected")
                missing = [kw for kw in expect_contains if kw not in combined]
                if missing:
                    status = "FAIL"
                    reasons.append(f"missing_expected_output:{','.join(missing)}")

            if status != "PASS":
                any_failed = True

            item: dict[str, Any] = {
                "name": name,
                "command": cmd_display,
                "case_type": "negative" if is_negative else "positive",
                "status": status,
                "exit_code": proc.returncode,
                "duration_ms": duration_ms,
                "output_bytes": combined_bytes,
                "tail_lines": tail,
                "summary_line": summary_line,
                "reasons": reasons,
            }
            if log_path:
                item["log_path"] = log_path
            results.append(item)

        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            any_failed = True
            partial = ""
            if exc.stdout:
                partial += exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else str(exc.stdout)
            if exc.stderr:
                partial += "\n" + (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr))
            non_empty = [ln for ln in partial.splitlines() if ln.strip()]
            log_path = _write_external_log(partial, idx) if len(partial.encode("utf-8")) > max_inline_bytes else ""
            item = {
                "name": name,
                "command": cmd_display,
                "case_type": "negative" if is_negative else "positive",
                "status": "INCOMPLETE",
                "exit_code": None,
                "duration_ms": duration_ms,
                "tail_lines": non_empty[-tail_lines_count:],
                "summary_line": non_empty[-1] if non_empty else "",
                "reasons": [f"timeout_after_{timeout_sec}s"],
            }
            if log_path:
                item["log_path"] = log_path
            results.append(item)
        except OSError as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            any_failed = True
            results.append(
                {
                    "name": name,
                    "command": cmd_display,
                    "case_type": "negative" if is_negative else "positive",
                    "status": "INCOMPLETE",
                    "exit_code": None,
                    "duration_ms": duration_ms,
                    "tail_lines": [],
                    "summary_line": "",
                    "reasons": [f"spawn_error:{exc}"],
                }
            )

    snap_after = _snapshot_worktree(cwd, repo_root)
    drift_details = _diff_snapshots(snap_before, snap_after)
    worktree_drift = len(drift_details) > 0
    if worktree_drift:
        any_failed = True

    overall = "PASS" if not any_failed else "FAIL"
    payload: dict[str, Any] = {
        "status": overall,
        "cwd": str(cwd.resolve()),
        "total_checks": len(results),
        "passed_checks": sum(1 for r in results if r["status"] == "PASS"),
        "failed_checks": sum(1 for r in results if r["status"] != "PASS"),
        "worktree_drift": worktree_drift,
        "drift_details": drift_details,
        "results": results,
    }
    if overall != "PASS":
        fix_parts: list[str] = []
        if worktree_drift:
            fix_parts.append("Unexpected worktree changes detected during checks; stop shipping, inspect preserved files, and keep checks read-only.")
        if any(r["status"] == "UNVERIFIED" for r in results):
            fix_parts.append("Confirm unverified candidate commands for this repository before running them.")
        if any(r["status"] in ("FAIL", "INCOMPLETE") for r in results):
            fix_parts.append("Fix failing or incomplete checks and inspect external log_path if output was truncated.")
        payload["fix"] = " ".join(fix_parts)
    return payload, (0 if overall == "PASS" else 2)


def _sha_matches(reviewed: str, target: str) -> bool:
    r = reviewed.strip().lower()
    t = target.strip().lower()
    if len(r) < 7 or len(t) < 7:
        return False
    return r == t or r.startswith(t) or t.startswith(r)


def run_audit_close(data: dict[str, Any]) -> tuple[dict[str, Any], int]:
    blockers: list[dict[str, str]] = []
    target_sha = str(data.get("target_sha") or "").strip()
    if not target_sha:
        blockers.append(
            {
                "code": "MISSING_TARGET_SHA",
                "message": "target_sha is required to verify review baseline alignment.",
                "fix": "Provide the locked HEAD SHA (or non-Git content manifest SHA) in target_sha.",
            }
        )

    expected_tasks = data.get("expected_tasks")
    if not isinstance(expected_tasks, list) or not expected_tasks:
        blockers.append(
            {
                "code": "NO_EXPECTED_TASKS",
                "message": "expected_tasks must be a non-empty list declared at dispatch time.",
                "fix": "Record all dispatched review tasks (including visual reviews or explicit exemptions) in expected_tasks.",
            }
        )
        expected_tasks = []

    reports = data.get("reports")
    if not isinstance(reports, list):
        reports = []

    required_kinds = [str(k).strip() for k in (data.get("required_kinds") or []) if str(k).strip()]
    dispatched_ids = [str(x).strip() for x in (data.get("dispatched_task_ids") or []) if str(x).strip()]

    expected_by_id: dict[str, dict[str, Any]] = {}
    covered_kinds: set[str] = set()
    for task in expected_tasks:
        if not isinstance(task, dict):
            continue
        tid = str(task.get("id") or "").strip()
        if not tid:
            blockers.append(
                {
                    "code": "INVALID_TASK_ENTRY",
                    "message": "Every entry in expected_tasks requires a non-empty 'id'.",
                    "fix": "Assign a unique task id to each dispatched review task.",
                }
            )
            continue
        if tid in expected_by_id:
            blockers.append(
                {
                    "code": "DUPLICATE_TASK_ID",
                    "message": f"Duplicate task id '{tid}' in expected_tasks.",
                    "fix": "Use unique ids for each dispatched review task.",
                }
            )
        expected_by_id[tid] = task
        kind = str(task.get("kind") or "").strip()
        if kind:
            covered_kinds.add(kind)
        if bool(task.get("exempt", False)) and not str(task.get("exempt_reason") or "").strip():
            blockers.append(
                {
                    "code": "INVALID_EXEMPTION",
                    "message": f"Task '{tid}' is marked exempt without an exempt_reason.",
                    "fix": "Provide an explicit exempt_reason or collect the review report.",
                }
            )

    if dispatched_ids:
        missing_from_expected = sorted(set(dispatched_ids) - set(expected_by_id))
        if missing_from_expected:
            blockers.append(
                {
                    "code": "DISPATCH_MANIFEST_MISMATCH",
                    "message": f"Dispatched task(s) omitted from expected_tasks: {', '.join(missing_from_expected)}.",
                    "fix": "Include every dispatched review task in expected_tasks so none are silently dropped.",
                }
            )

    for req_kind in required_kinds:
        if req_kind not in covered_kinds:
            blockers.append(
                {
                    "code": "MISSING_REQUIRED_KIND",
                    "message": f"Required review kind '{req_kind}' is missing from both expected_tasks and reports.",
                    "fix": f"Dispatch and collect a '{req_kind}' review (or register an explicit exemption with reason).",
                }
            )

    reports_by_id: dict[str, dict[str, Any]] = {}
    for rep in reports:
        if not isinstance(rep, dict):
            continue
        tid = str(rep.get("task_id") or "").strip()
        if not tid:
            blockers.append(
                {
                    "code": "INVALID_REPORT_ENTRY",
                    "message": "Report entry is missing 'task_id'.",
                    "fix": "Attach the matching dispatched task_id to every report.",
                }
            )
            continue
        if tid in reports_by_id:
            blockers.append(
                {
                    "code": "DUPLICATE_REPORT",
                    "message": f"Multiple reports submitted for task '{tid}'.",
                    "fix": "Provide the single latest report per task_id.",
                }
            )
        reports_by_id[tid] = rep
        if tid not in expected_by_id:
            blockers.append(
                {
                    "code": "UNEXPECTED_REPORT",
                    "message": f"Report for '{tid}' is not listed in expected_tasks.",
                    "fix": "Reconcile expected_tasks with all dispatched review tasks.",
                }
            )

    all_findings: dict[str, dict[str, Any]] = {}
    prior_open = data.get("prior_open_findings") or []
    if isinstance(prior_open, list):
        for idx, pf in enumerate(prior_open, 1):
            if not isinstance(pf, dict):
                blockers.append(
                    {
                        "code": "INVALID_FINDING_ID",
                        "message": f"prior_open_findings[{idx}] is not an object with a non-empty 'id'.",
                        "fix": "Assign a non-empty string 'id' to every entry in prior_open_findings.",
                    }
                )
                continue
            fid = str(pf.get("id") or "").strip()
            if not fid:
                blockers.append(
                    {
                        "code": "INVALID_FINDING_ID",
                        "message": f"prior_open_findings[{idx}] is missing a non-empty 'id'.",
                        "fix": "Assign a unique non-empty 'id' to every carried-over finding.",
                    }
                )
                continue
            all_findings[fid] = {
                "id": fid,
                "severity": str(pf.get("severity") or "P1").upper(),
                "summary": str(pf.get("summary") or "").strip(),
                "source": "prior_round",
            }

    for tid, task in expected_by_id.items():
        if bool(task.get("exempt", False)):
            continue
        rep = reports_by_id.get(tid)
        if rep is None:
            blockers.append(
                {
                    "code": "MISSING_REPORT",
                    "message": f"Expected review task '{tid}' has no report; missing reports never count as zero findings.",
                    "fix": f"Collect the full report for '{tid}' on baseline {target_sha[:12]} before closing.",
                }
            )
            continue
        if bool(rep.get("truncated", False)) or bool(rep.get("raw_incomplete", False)):
            blockers.append(
                {
                    "code": "TRUNCATED_REPORT",
                    "message": f"Report for '{tid}' is truncated or incomplete.",
                    "fix": f"Read the complete report for '{tid}' before closing.",
                }
            )
        rep_sha = str(rep.get("reviewed_sha") or "").strip()
        if target_sha and not _sha_matches(rep_sha, target_sha):
            blockers.append(
                {
                    "code": "SHA_MISMATCH",
                    "message": f"Report for '{tid}' reviewed '{rep_sha or '<missing>'}' instead of target '{target_sha}'.",
                    "fix": f"Re-run '{tid}' against the latest locked baseline '{target_sha}'.",
                }
            )
        verdict = str(rep.get("verdict") or "").strip().upper()
        if verdict not in {"PASS", "REJECT"}:
            blockers.append(
                {
                    "code": "INVALID_VERDICT",
                    "message": f"Report for '{tid}' has invalid verdict '{verdict or '<missing>'}'.",
                    "fix": "Ensure the reviewer outputs an explicit PASS or REJECT verdict.",
                }
            )
        rep_findings = rep.get("findings") or []
        if verdict == "REJECT" and not rep_findings and not prior_open:
            blockers.append(
                {
                    "code": "REJECT_WITHOUT_FINDINGS",
                    "message": f"Report for '{tid}' returned REJECT without listing any findings.",
                    "fix": "Record each blocking finding from the REJECT report in findings.",
                }
            )
        if isinstance(rep_findings, list):
            for idx, f in enumerate(rep_findings, 1):
                if not isinstance(f, dict):
                    blockers.append(
                        {
                            "code": "INVALID_FINDING_ID",
                            "message": f"Report '{tid}' findings[{idx}] is not a valid object with an 'id'.",
                            "fix": "Provide an object with a non-empty string 'id' for every finding.",
                        }
                    )
                    continue
                fid = str(f.get("id") or "").strip()
                if not fid:
                    blockers.append(
                        {
                            "code": "INVALID_FINDING_ID",
                            "message": f"Report '{tid}' findings[{idx}] is missing a non-empty 'id'.",
                            "fix": "Assign a unique non-empty 'id' to every finding so none can be silently dropped.",
                        }
                    )
                    continue
                all_findings[fid] = {
                    "id": fid,
                    "severity": str(f.get("severity") or "P1").upper(),
                    "summary": str(f.get("summary") or "").strip(),
                    "source": tid,
                }

    resolutions = data.get("resolutions") or []
    res_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(resolutions, list):
        for res in resolutions:
            if not isinstance(res, dict):
                continue
            fid = str(res.get("finding_id") or "").strip()
            if fid:
                res_by_id[fid] = res

    deferred_items: list[dict[str, str]] = []
    delivery_summary = data.get("delivery_summary")
    zero_findings_exempt = False

    if not all_findings:
        if not blockers:
            zero_findings_exempt = True
    else:
        for fid, fobj in all_findings.items():
            res = res_by_id.get(fid)
            if res is None:
                blockers.append(
                    {
                        "code": "UNRESOLVED_FINDING",
                        "message": f"Finding '{fid}' ({fobj['severity']}, source={fobj['source']}) has no closure record.",
                        "fix": f"Add a closure entry for '{fid}' (fixed, merged, script_pollution, or deferred).",
                    }
                )
                continue

            status = str(res.get("status") or "").strip().lower()
            if status == "fixed":
                if not str(res.get("retest_evidence") or "").strip():
                    blockers.append(
                        {
                            "code": "MISSING_RETEST_EVIDENCE",
                            "message": f"Finding '{fid}' is marked fixed without retest_evidence.",
                            "fix": f"Attach concrete retest command/output evidence for '{fid}'.",
                        }
                    )
            elif status == "merged":
                target_id = str(res.get("merged_into") or "").strip()
                if not target_id or target_id == fid or target_id not in all_findings:
                    blockers.append(
                        {
                            "code": "INVALID_MERGE",
                            "message": f"Finding '{fid}' claims merged_into '{target_id or '<empty>'}' which is invalid.",
                            "fix": "Point merged_into to another valid finding ID in the same ledger while keeping original IDs.",
                        }
                    )
                elif target_id not in res_by_id or str(res_by_id[target_id].get("status") or "").lower() == "merged":
                    blockers.append(
                        {
                            "code": "UNCLOSED_MERGE_TARGET",
                            "message": f"Finding '{fid}' merged into '{target_id}', which itself is not closed.",
                            "fix": f"Close target finding '{target_id}' with concrete evidence or compliant deferral.",
                        }
                    )
            elif status == "script_pollution":
                ev = str(res.get("script_pollution_evidence") or "").strip()
                preserved = res.get("preserved_trigger_condition")
                if not ev or preserved is not True:
                    blockers.append(
                        {
                            "code": "MISSING_INTERACTION_EVIDENCE",
                            "message": (
                                f"Finding '{fid}' claims script_pollution without interaction evidence "
                                "preserving the original trigger condition."
                            ),
                            "fix": (
                                f"Provide real interaction evidence for '{fid}' under the original trigger condition "
                                "(do not bypass by altering capture scripts alone)."
                            ),
                        }
                    )
            elif status == "deferred":
                reason = str(res.get("defer_reason") or "").strip()
                approver = str(res.get("defer_approved_by") or "").strip()
                if not reason:
                    blockers.append(
                        {
                            "code": "MISSING_DEFER_REASON",
                            "message": f"Deferred finding '{fid}' is missing defer_reason.",
                            "fix": f"Explain why '{fid}' is deferred so it can be recorded in the delivery summary.",
                        }
                    )
                if fobj["severity"] == "P1" and not approver:
                    blockers.append(
                        {
                            "code": "UNAPPROVED_P1_DEFER",
                            "message": f"Blocking P1 finding '{fid}' cannot be deferred without explicit approval.",
                            "fix": f"Fix '{fid}' or record explicit user authorization in defer_approved_by.",
                        }
                    )
                deferred_entry = {
                    "finding_id": fid,
                    "severity": fobj["severity"],
                    "summary": fobj["summary"],
                    "defer_reason": reason,
                    "defer_approved_by": approver,
                }
                deferred_items.append(deferred_entry)
                if isinstance(delivery_summary, str):
                    if fid not in delivery_summary and (not fobj["summary"] or fobj["summary"] not in delivery_summary):
                        blockers.append(
                            {
                                "code": "DEFER_MISSING_IN_SUMMARY",
                                "message": f"Deferred finding '{fid}' is missing from delivery_summary.",
                                "fix": f"Include deferred item '{fid}' and its reason in the delivery summary.",
                            }
                        )
            else:
                blockers.append(
                    {
                        "code": "INVALID_CLOSURE_STATUS",
                        "message": f"Finding '{fid}' has unsupported closure status '{status or '<empty>'}'.",
                        "fix": "Use one of: fixed, merged, script_pollution, deferred.",
                    }
                )

    deferred_lines = [
        f"- [{d['severity']}] {d['finding_id']}: {d['summary']} (reason: {d['defer_reason']}"
        + (f", approved_by: {d['defer_approved_by']}" if d["defer_approved_by"] else "")
        + ")"
        for d in deferred_items
    ]

    overall = "PASS" if not blockers else "BLOCKED"
    payload: dict[str, Any] = {
        "status": overall,
        "target_sha": target_sha,
        "tasks_expected": len(expected_by_id),
        "reports_received": len(reports_by_id),
        "total_findings": len(all_findings),
        "zero_findings_exempt": zero_findings_exempt,
        "deferred_items": deferred_items,
        "deferred_summary_lines": deferred_lines,
        "blockers": blockers,
    }
    if blockers:
        payload["fix"] = "Resolve all reported closure blockers and re-run review_kit.py audit-close."
    return payload, (0 if overall == "PASS" else 2)


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic 3-in-1 read-only review workbench (brief, check, audit-close).")
    sub = ap.add_subparsers(dest="subcmd")

    p_brief = sub.add_parser("brief", help="Capture compact change snapshot or non-Git content fingerprints.")
    p_brief.add_argument("--cwd", default=".", help="Target project directory.")
    p_brief.add_argument("--base", default="", help="Baseline commit or branch ref.")
    p_brief.add_argument("--head", default="HEAD", help="Target head ref (default HEAD).")
    p_brief.add_argument("--prev-reviewed", default="", help="Previous reviewed SHA for incremental re-review.")
    p_brief.add_argument("--paths", action="append", default=[], help="Optional exclusive path boundary filter(s).")
    p_brief.add_argument("--max-diff-lines", type=int, default=DEFAULT_MAX_DIFF_LINES)
    p_brief.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    p_brief.add_argument("--max-total-bytes", type=int, default=DEFAULT_MAX_TOTAL_BYTES)
    p_brief.add_argument("--whole-read-limit", type=int, default=DEFAULT_WHOLE_READ_LIMIT)
    p_brief.add_argument("--show-old", default="", help="Inspect old/deleted file content at --base.")
    p_brief.add_argument("--start-line", type=int, default=1)
    p_brief.add_argument("--end-line", type=int, default=200)

    p_check = sub.add_parser("check", help="Run confirmed batch checks with per-item timeouts, tail guarantees, and worktree drift guard.")
    p_check.add_argument("--cwd", default=".", help="Target project directory.")
    p_check.add_argument("--cmd", action="append", default=[], help="Explicit positive check command (repeatable).")
    p_check.add_argument("--spec-file", default="", help="JSON file containing list of check specs.")
    p_check.add_argument("--spec-json", default="", help="Inline JSON array of check specs.")
    p_check.add_argument("--allowlist-file", default="", help="Optional JSON list of explicitly approved commands for this repo.")
    p_check.add_argument("--discover-only", action="store_true", help="List candidate commands as UNVERIFIED without executing.")
    p_check.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SEC, help="Default per-command timeout in seconds.")
    p_check.add_argument("--tail-lines", type=int, default=DEFAULT_TAIL_LINES)
    p_check.add_argument("--max-inline-bytes", type=int, default=DEFAULT_MAX_INLINE_BYTES)
    p_check.add_argument("--no-bytecode", action="store_true", default=True)

    p_close = sub.add_parser("audit-close", help="Verify review findings and visual closure ledger completeness.")
    p_close.add_argument("--input", default="", help="Path to JSON ledger file (or '-' for stdin).")
    p_close.add_argument("--json", dest="inline_json", default="", help="Inline JSON ledger string.")

    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not args.subcmd:
        return _fail(
            {
                "status": "ERROR",
                "code": "MISSING_SUBCOMMAND",
                "error": "No subcommand specified.",
                "fix": "Run with one of: brief, check, audit-close (pass --help for options).",
            }
        )

    if args.subcmd == "brief":
        res, err = run_brief(
            cwd=Path(args.cwd),
            base=args.base.strip() or None,
            head=args.head.strip() or "HEAD",
            prev_reviewed=args.prev_reviewed.strip() or None,
            paths=args.paths,
            max_diff_lines=args.max_diff_lines,
            max_file_bytes=args.max_file_bytes,
            max_total_bytes=args.max_total_bytes,
            whole_read_limit=args.whole_read_limit,
            show_old=args.show_old.strip() or None,
            start_line=args.start_line,
            end_line=args.end_line,
        )
        if err is not None:
            return _fail(err)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.subcmd == "check":
        cmd_specs: list[dict[str, Any]] = []
        for idx, raw_cmd in enumerate(args.cmd, 1):
            cmd_specs.append({"name": f"cmd-{idx}", "command": raw_cmd})
        if args.spec_file:
            sp = Path(args.spec_file)
            if not sp.is_file():
                return _fail({"status": "FAIL", "code": "SPEC_FILE_NOT_FOUND", "error": f"Missing {sp}", "fix": "Pass a valid --spec-file path."})
            try:
                loaded = json.loads(sp.read_text(encoding="utf-8"))
                if not isinstance(loaded, list):
                    raise ValueError("expected JSON list")
                cmd_specs.extend(loaded)
            except (json.JSONDecodeError, ValueError) as exc:
                return _fail({"status": "FAIL", "code": "INVALID_SPEC_JSON", "error": str(exc), "fix": "Provide a JSON array of command spec objects."})
        if args.spec_json:
            try:
                loaded = json.loads(args.spec_json)
                if not isinstance(loaded, list):
                    raise ValueError("expected JSON list")
                cmd_specs.extend(loaded)
            except (json.JSONDecodeError, ValueError) as exc:
                return _fail({"status": "FAIL", "code": "INVALID_SPEC_JSON", "error": str(exc), "fix": "Provide a valid JSON array to --spec-json."})

        allowlist: set[str] | None = None
        if args.allowlist_file:
            ap_file = Path(args.allowlist_file)
            if not ap_file.is_file():
                return _fail({"status": "FAIL", "code": "ALLOWLIST_NOT_FOUND", "error": f"Missing {ap_file}", "fix": "Pass an existing --allowlist-file."})
            try:
                raw_allow = json.loads(ap_file.read_text(encoding="utf-8"))
                if not isinstance(raw_allow, list):
                    raise ValueError("expected JSON list of strings")
                allowlist = {str(x).strip() for x in raw_allow if str(x).strip()}
            except (json.JSONDecodeError, ValueError) as exc:
                return _fail({"status": "FAIL", "code": "INVALID_ALLOWLIST", "error": str(exc), "fix": "Provide a JSON list of approved commands."})

        payload, code = run_check(
            cwd=Path(args.cwd),
            commands=cmd_specs,
            allowlist=allowlist,
            discover_only=args.discover_only,
            default_timeout=args.timeout,
            tail_lines_count=args.tail_lines,
            max_inline_bytes=args.max_inline_bytes,
            no_bytecode=args.no_bytecode,
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return code

    if args.subcmd == "audit-close":
        raw_text = ""
        if args.inline_json:
            raw_text = args.inline_json
        elif args.input == "-":
            raw_text = sys.stdin.read()
        elif args.input:
            ip = Path(args.input)
            if not ip.is_file():
                return _fail({"status": "BLOCKED", "code": "INPUT_NOT_FOUND", "error": f"Missing {ip}", "fix": "Pass a valid JSON file to --input."})
            raw_text = ip.read_text(encoding="utf-8")
        else:
            return _fail({"status": "BLOCKED", "code": "MISSING_INPUT", "error": "Provide --input or --json.", "fix": "Pass a closure ledger JSON via --input <file> or --json <str>."})
        try:
            data = json.loads(raw_text)
            if not isinstance(data, dict):
                raise ValueError("expected JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            return _fail({"status": "BLOCKED", "code": "INVALID_JSON", "error": str(exc), "fix": "Fix JSON syntax in the audit-close payload."})
        payload, code = run_audit_close(data)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return code

    return _fail({"status": "ERROR", "code": "UNKNOWN_SUBCOMMAND", "error": f"Unknown command {args.subcmd}", "fix": "Use brief, check, or audit-close."})


if __name__ == "__main__":
    raise SystemExit(main())
