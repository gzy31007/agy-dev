#!/usr/bin/env python3
"""Deterministic preflight checker for swarm-ship merges, releases, and PR handoffs (stdlib only)."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

_SHARED_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SHARED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_SCRIPTS))

import spec_hub  # noqa: E402

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]

SEMVER_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
SECRET_PATTERNS = (
    ("token_prefix", re.compile("(" + "ghp" + "_|" + "gho" + "_|" + "github" + "_pat_|" + "sk-[A-Za-z0-9]{16,})")),
    ("windows_user_path", re.compile(r"[A-Za-z]:" + r"\\Users\\", re.IGNORECASE)),
    ("unix_home_path", re.compile(r"(?:/Users/|/home/)[A-Za-z0-9._-]+")),
)
VERSION_CANDIDATES = (
    "plugin.json",
    "package.json",
    "pyproject.toml",
    "Cargo.toml",
    "VERSION",
)
IGNORED_VERSION_SUBDIRS = frozenset(
    {
        "node_modules",
        "venv",
        "__pycache__",
        "dist",
        "build",
        "target",
        "out",
        "coverage",
        "vendor",
        "tests",
        "test",
        "__tests__",
        "fixtures",
        "docs",
        "doc",
        "tmp",
        "temp",
    }
)


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _detect_base_branch(repo_root: Path, explicit: str | None) -> str | None:
    if explicit:
        ref = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/heads/{explicit}")
        if ref.returncode == 0:
            return explicit
        remote_ref = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{explicit}")
        if remote_ref.returncode == 0:
            return explicit
        return None

    sym = _run_git(repo_root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if sym.returncode == 0 and "/" in sym.stdout.strip():
        candidate = sym.stdout.strip().split("/", 1)[1]
        if _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/heads/{candidate}").returncode == 0:
            return candidate

    for name in ("main", "master"):
        if _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0:
            return name
    return None


TOML_SECTION_RE = re.compile(r"^\s*\[(\[)?([^\[\]]+)\](?(1)\])\s*(?:#.*)?$")
TOML_VERSION_RE = re.compile(r"""^\s*version\s*=\s*["']([^"']+)["']\s*(?:#.*)?$""")


def _extract_toml_version_fallback(text: str, section_paths: tuple[tuple[str, ...], ...]) -> str:
    allowed = {".".join(parts): None for parts in section_paths}
    found: dict[str, str] = {}
    current_section = ""
    for line in text.splitlines():
        sec = TOML_SECTION_RE.match(line)
        if sec:
            if sec.group(1):
                current_section = ""
            else:
                current_section = ".".join(part.strip().strip("\"'") for part in sec.group(2).split("."))
            continue
        if current_section not in allowed or current_section in found:
            continue
        m = TOML_VERSION_RE.match(line)
        if m:
            val = m.group(1).strip()
            if val:
                found[current_section] = val
    for parts in section_paths:
        key = ".".join(parts)
        if key in found:
            return found[key]
    return ""


def _extract_toml_version(filename: str, text: str) -> str:
    if filename == "pyproject.toml":
        section_paths: tuple[tuple[str, ...], ...] = (("project",), ("tool", "poetry"))
    elif filename == "Cargo.toml":
        section_paths = (("package",), ("workspace", "package"))
    else:
        return ""

    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except ValueError:
            return _extract_toml_version_fallback(text, section_paths)
        if isinstance(data, dict):
            for parts in section_paths:
                node: object = data
                for key in parts:
                    if not isinstance(node, dict) or key not in node:
                        node = None
                        break
                    node = node[key]
                if isinstance(node, dict):
                    val = node.get("version")
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        return ""

    return _extract_toml_version_fallback(text, section_paths)


def _extract_version(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.name.endswith(".json"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                val = data.get("version")
                return val.strip() if isinstance(val, str) else ""
        except json.JSONDecodeError:
            return ""
        return ""
    if path.name.endswith(".toml"):
        return _extract_toml_version(path.name, text)
    return text.strip().splitlines()[0].strip() if text.strip() else ""


def _detect_version_files(repo_root: Path) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for rel in VERSION_CANDIDATES:
        path = repo_root / rel
        if not path.is_file():
            continue
        found.append({"path": rel, "version": _extract_version(path)})

    for child in sorted(repo_root.iterdir(), key=lambda p: p.name):
        if (
            not child.is_dir()
            or child.is_symlink()
            or child.name.startswith(".")
            or child.name.lower() in IGNORED_VERSION_SUBDIRS
        ):
            continue
        for name in VERSION_CANDIDATES:
            path = child / name
            if not path.is_file() or path.is_symlink():
                continue
            version = _extract_version(path)
            if version:
                found.append({"path": f"{child.name}/{name}", "version": version})
    return found


def _find_base_branch_worktree(repo_root: Path, base_branch: str) -> str:
    proc = _run_git(repo_root, "worktree", "list", "--porcelain")
    if proc.returncode != 0:
        return ""
    target_ref = f"refs/heads/{base_branch}"
    resolved_root = repo_root.resolve()
    current_wt = ""
    current_branch_ref = ""

    def _match(wt_path: str, branch_ref: str) -> str:
        if not wt_path or branch_ref != target_ref:
            return ""
        resolved_wt = Path(wt_path).resolve()
        if resolved_wt == resolved_root:
            return ""
        return str(resolved_wt)

    for line in proc.stdout.splitlines():
        if not line.strip():
            hit = _match(current_wt, current_branch_ref)
            if hit:
                return hit
            current_wt = ""
            current_branch_ref = ""
            continue
        if line.startswith("worktree "):
            current_wt = line[len("worktree "):]
        elif line.startswith("branch "):
            current_branch_ref = line[len("branch "):].strip()

    return _match(current_wt, current_branch_ref)


def _detect_stacked_branches(repo_root: Path, base_branch: str, current_branch: str) -> list[str]:
    proc = _run_git(
        repo_root,
        "branch",
        "--format=%(refname:short)",
        "--merged",
        "HEAD",
        "--no-merged",
        base_branch,
    )
    if proc.returncode != 0:
        return []
    excluded = {base_branch, current_branch}
    branches = [
        line.strip()
        for line in proc.stdout.splitlines()
        if line.strip() and line.strip() not in excluded
    ]
    return sorted(set(branches))


def _scan_added_diff_secrets(repo_root: Path, base_ref: str) -> list[str]:
    proc = _run_git(repo_root, "diff", "--unified=0", f"{base_ref}..HEAD")
    if proc.returncode != 0:
        return []
    hits: list[str] = []
    current_file = ""
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        content = line[1:]
        if "re.compile(" in content:
            continue
        for label, pat in SECRET_PATTERNS:
            if pat.search(content):
                hits.append(f"{current_file}: {label}")
    return sorted(set(hits))


def preflight_ship(
    cwd: Path,
    mode: str = "merge",
    base: str | None = None,
    tag: str | None = None,
    reviewed_sha: str | None = None,
    max_files: int = 50,
    spec_ref: str | None = None,
    spec_root: Path | None = None,
    brain_root: Path | None = None,
) -> dict:
    blockers: list[dict[str, str]] = []
    warnings: list[str] = []
    spec_summary: dict[str, object] | None = None
    effective_reviewed_sha = reviewed_sha

    if spec_ref and spec_ref.strip():
        spec_info, spec_err = spec_hub.resolve_spec(
            spec_ref,
            spec_root=spec_root,
            brain_root=brain_root,
            cwd=cwd,
        )
        if spec_err is not None or spec_info is None:
            blockers.append(
                {
                    "code": "SPEC_NOT_FOUND",
                    "message": str((spec_err or {}).get("error") or f"Failed to resolve Spec '{spec_ref}'."),
                    "fix": str((spec_err or {}).get("fix") or "Verify the --spec reference and retry."),
                }
            )
        elif spec_info.get("kind") == "detail":
            main_id = str(spec_info.get("main_spec_id") or "")
            blockers.append(
                {
                    "code": "DETAIL_SPEC_NOT_SHIPPABLE",
                    "message": f"Detail page '{spec_ref}' cannot be shipped independently; detail pages share the main Spec lifecycle.",
                    "fix": f"Pass the main Spec ID instead: --spec {main_id}" if main_id else "Pass the main Spec ID instead.",
                }
            )
        else:
            spec_reviewed = str(spec_info.get("reviewed_sha") or "").strip()
            if not effective_reviewed_sha and spec_reviewed:
                effective_reviewed_sha = spec_reviewed
            if spec_info.get("review_stale"):
                blockers.append(
                    {
                        "code": "STALE_REVIEW_AFTER_SPEC_CHANGE",
                        "message": (
                            f"Spec body, execution contract, or detail page changed after review "
                            f"'{spec_info.get('stale_reviewed_sha')}'; old review is historical only."
                        ),
                        "fix": "Re-verify the Spec changes via incremental review and record the new reviewed SHA before shipping.",
                    }
                )
            elif str(spec_info.get("schema") or "") == spec_hub.CURRENT_SPEC_SCHEMA and str(spec_info.get("status") or "") == "draft":
                blockers.append(
                    {
                        "code": "SPEC_NOT_READY",
                        "message": f"Spec '{spec_info.get('spec_id')}' is still in 'draft' status and has not passed finalization preflight.",
                        "fix": "Finalize the Spec via preflight and record --status ready before shipping.",
                    }
                )
            elif str(spec_info.get("schema") or "") == spec_hub.CURRENT_SPEC_SCHEMA and bool(spec_info.get("spec_modified_since_ready")):
                blockers.append(
                    {
                        "code": "SPEC_MODIFIED_AFTER_FINALIZE",
                        "message": (
                            f"Spec '{spec_info.get('spec_id')}' content fingerprint ({spec_info.get('fingerprint')}) "
                            f"differs from finalized fingerprint ({spec_info.get('locked_fp')})."
                        ),
                        "fix": "Re-run finalization preflight, record --status ready, and re-verify before shipping.",
                    }
                )
            for w in spec_info.get("warnings", []):
                warnings.append(str(w))
            deferred_notes = list(spec_info.get("deferred_notes") or [])
            if deferred_notes:
                warnings.append(f"Spec carries {len(deferred_notes)} deferred exemption note(s): {'; '.join(deferred_notes)}")
            spec_summary = {
                "spec_id": spec_info.get("spec_id", ""),
                "path": spec_info.get("path", ""),
                "status": spec_info.get("status", ""),
                "schema": spec_info.get("schema", ""),
                "fingerprint": spec_info.get("fingerprint", ""),
                "locked_fp": spec_info.get("locked_fp", ""),
                "spec_modified_since_ready": bool(spec_info.get("spec_modified_since_ready", False)),
                "reviewed_sha": spec_reviewed,
                "stale_reviewed_sha": spec_info.get("stale_reviewed_sha", ""),
                "review_stale": bool(spec_info.get("review_stale", False)),
                "deferred_notes": deferred_notes,
                "unresolved_questions": int(spec_info.get("unresolved_questions") or 0),
                "unresolved_todos": int(spec_info.get("unresolved_todos") or 0),
                "draft_details": [str(d.get("topic") or "") for d in spec_info.get("draft_details", [])],
                "details_count": len(spec_info.get("details", [])),
            }

    if max_files < 0:
        return {
            "status": "BLOCKED",
            "mode": mode,
            "blockers": [
                {
                    "code": "INVALID_MAX_FILES",
                    "message": f"Invalid --max-files value '{max_files}'; must be >= 0.",
                    "fix": "Pass a non-negative integer for --max-files (use 0 for unlimited).",
                }
            ],
            "warnings": [],
        }

    if not cwd.is_dir():
        return {
            "status": "BLOCKED",
            "mode": mode,
            "blockers": [
                {
                    "code": "INVALID_CWD",
                    "message": f"Directory does not exist: {cwd}",
                    "fix": "Pass an existing Git repository directory for --cwd.",
                }
            ],
            "warnings": [],
        }

    top = _run_git(cwd, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return {
            "status": "BLOCKED",
            "mode": mode,
            "blockers": [
                {
                    "code": "NOT_GIT_REPO",
                    "message": f"Directory is not inside a Git repository: {cwd}",
                    "fix": "Run preflight_ship.py inside a valid Git repository.",
                }
            ],
            "warnings": [],
        }

    repo_root = Path(top.stdout.strip()).resolve()
    status_proc = _run_git(repo_root, "status", "--porcelain")
    dirty_lines = [ln for ln in status_proc.stdout.splitlines() if ln.strip()]
    if dirty_lines:
        blockers.append(
            {
                "code": "DIRTY_WORKTREE",
                "message": f"Working tree has {len(dirty_lines)} uncommitted or untracked entry(s).",
                "fix": "Commit, stash, or clean temporary files until 'git status --porcelain' is empty.",
            }
        )

    branch_proc = _run_git(repo_root, "symbolic-ref", "--quiet", "--short", "HEAD")
    current_branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else ""
    if not current_branch:
        blockers.append(
            {
                "code": "DETACHED_HEAD",
                "message": "HEAD is detached and not on a named branch.",
                "fix": "Checkout the feature or release branch before shipping.",
            }
        )

    head_sha = _run_git(repo_root, "rev-parse", "HEAD").stdout.strip()
    base_branch = _detect_base_branch(repo_root, base)
    if not base_branch:
        blockers.append(
            {
                "code": "MISSING_BASE_BRANCH",
                "message": f"Could not resolve base branch ({base or 'auto-detect'}).",
                "fix": "Pass --base <branch> explicitly (for example --base main).",
            }
        )

    base_sha = ""
    base_branch_worktree = ""
    remote_base_ref = ""
    remote_base_sha = ""
    commits_ahead = 0
    commits_behind = 0
    local_base_ahead = 0
    remote_commits_ahead = 0
    stacked_branches: list[str] = []
    changed_files: list[str] = []
    remote_changed_files: list[str] = []
    commit_subjects: list[str] = []
    resolved_reviewed_sha = ""
    unreviewed_commits_after_review: list[str] = []
    unreviewed_files_after_review: list[str] = []
    recommended_strategy = "squash"

    if base_branch:
        base_sha = _run_git(repo_root, "rev-parse", base_branch).stdout.strip()
        remote_candidate = f"origin/{base_branch}"
        remote_check = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote_candidate}")
        if remote_check.returncode == 0:
            remote_base_ref = remote_candidate
            remote_base_sha = remote_check.stdout.strip()
            base_sync = _run_git(repo_root, "rev-list", "--left-right", "--count", f"{remote_base_ref}...{base_branch}")
            if base_sync.returncode == 0:
                b_parts = base_sync.stdout.strip().split()
                if len(b_parts) == 2:
                    local_base_ahead = int(b_parts[1])
        if current_branch == base_branch:
            if mode in {"merge", "pr"}:
                blockers.append(
                    {
                        "code": "ON_BASE_BRANCH",
                        "message": f"Current branch '{current_branch}' is the base branch.",
                        "fix": f"Checkout your feature branch before running --mode {mode}.",
                    }
                )
            else:
                recommended_strategy = "tag-only"
            if remote_base_ref:
                r_counts = _run_git(repo_root, "rev-list", "--left-right", "--count", f"{remote_base_ref}...HEAD")
                if r_counts.returncode == 0:
                    r_parts = r_counts.stdout.strip().split()
                    if len(r_parts) == 2:
                        remote_commits_ahead = int(r_parts[1])
                r_diff = _run_git(repo_root, "diff", "--name-status", f"{remote_base_ref}..HEAD")
                remote_changed_files = [ln for ln in r_diff.stdout.splitlines() if ln.strip()]
                if local_base_ahead > 0 and mode == "release":
                    warnings.append(
                        f"Local base '{base_branch}' is {local_base_ahead} commit(s) ahead of '{remote_base_ref}'; "
                        f"pushing '{base_branch}' will also publish those {local_base_ahead} unpushed commit(s)."
                    )
        elif current_branch:
            base_branch_worktree = _find_base_branch_worktree(repo_root, base_branch)
            if base_branch_worktree and mode in {"merge", "release"}:
                wt_path = Path(base_branch_worktree)
                if not wt_path.is_dir():
                    blockers.append(
                        {
                            "code": "BASE_WORKTREE_MISSING",
                            "message": f"Base branch '{base_branch}' is registered to missing worktree '{base_branch_worktree}'.",
                            "fix": "Run 'git worktree prune' and retry preflight.",
                        }
                    )
                else:
                    wt_status = _run_git(wt_path, "status", "--porcelain")
                    wt_dirty = [ln for ln in wt_status.stdout.splitlines() if ln.strip()]
                    if wt_status.returncode != 0 or wt_dirty:
                        blockers.append(
                            {
                                "code": "BASE_WORKTREE_DIRTY",
                                "message": (
                                    f"Base branch '{base_branch}' is checked out in worktree '{base_branch_worktree}' "
                                    f"with {len(wt_dirty)} uncommitted or untracked entry(s)."
                                    if wt_status.returncode == 0
                                    else f"Failed to inspect base branch worktree '{base_branch_worktree}'."
                                ),
                                "fix": f"Clean, commit, or stash uncommitted changes in '{base_branch_worktree}' before running --mode {mode}.",
                            }
                        )
                    else:
                        warnings.append(
                            f"Base branch '{base_branch}' is already checked out in worktree '{base_branch_worktree}'; "
                            f"run merge/tag commands inside '{base_branch_worktree}' instead of 'git checkout {base_branch}' in the current worktree."
                        )

            counts = _run_git(repo_root, "rev-list", "--left-right", "--count", f"{base_branch}...HEAD")
            if counts.returncode == 0:
                parts = counts.stdout.strip().split()
                if len(parts) == 2:
                    commits_behind, commits_ahead = int(parts[0]), int(parts[1])
            if commits_ahead == 0:
                blockers.append(
                    {
                        "code": "NO_AHEAD_COMMITS",
                        "message": f"Branch '{current_branch}' has no commits ahead of '{base_branch}'.",
                        "fix": "Commit your changes on the feature branch before shipping.",
                    }
                )
            if commits_behind > 0:
                blockers.append(
                    {
                        "code": "BASE_DIVERGED",
                        "message": f"Base branch '{base_branch}' is {commits_behind} commit(s) ahead of '{current_branch}'.",
                        "fix": f"Rebase or merge '{base_branch}' into '{current_branch}', re-run verification, then retry.",
                    }
                )
            recommended_strategy = "ff-only" if commits_ahead == 1 else "squash"
            stacked_branches = _detect_stacked_branches(repo_root, base_branch, current_branch)
            if stacked_branches:
                joined = ", ".join(stacked_branches)
                warnings.append(
                    f"Branch '{current_branch}' includes unmerged local feature branch(es) not yet in '{base_branch}': "
                    f"{joined}; shipping '{current_branch}' will also bundle their commits."
                )
            diff_names = _run_git(repo_root, "diff", "--name-status", f"{base_branch}..HEAD")
            changed_files = [ln for ln in diff_names.stdout.splitlines() if ln.strip()]
            log_proc = _run_git(repo_root, "log", "--format=%s", f"{base_branch}..HEAD")
            commit_subjects = [ln for ln in log_proc.stdout.splitlines() if ln.strip()]
            secret_hits = _scan_added_diff_secrets(repo_root, base_branch)

            if remote_base_ref:
                r_counts = _run_git(repo_root, "rev-list", "--left-right", "--count", f"{remote_base_ref}...HEAD")
                remote_commits_behind = 0
                if r_counts.returncode == 0:
                    r_parts = r_counts.stdout.strip().split()
                    if len(r_parts) == 2:
                        remote_commits_behind, remote_commits_ahead = int(r_parts[0]), int(r_parts[1])
                r_diff = _run_git(repo_root, "diff", "--name-status", f"{remote_base_ref}..HEAD")
                remote_changed_files = [ln for ln in r_diff.stdout.splitlines() if ln.strip()]
                if mode in {"merge", "release"} and local_base_ahead > 0:
                    warnings.append(
                        f"Local base '{base_branch}' is {local_base_ahead} commit(s) ahead of '{remote_base_ref}'; "
                        f"pushing '{base_branch}' will also publish those {local_base_ahead} unpushed commit(s)."
                    )
                if mode == "pr":
                    if local_base_ahead > 0:
                        blockers.append(
                            {
                                "code": "LOCAL_BASE_AHEAD_OF_REMOTE",
                                "message": (
                                    f"Local base '{base_branch}' is {local_base_ahead} commit(s) ahead of '{remote_base_ref}', "
                                    f"so a PR against '{base_branch}' would carry {remote_commits_ahead} commit(s) "
                                    f"and {len(remote_changed_files)} file(s) instead of {commits_ahead} commit(s)."
                                ),
                                "fix": (
                                    f"Run 'git fetch origin', then either push '{base_branch}' first or rebase "
                                    f"'{current_branch}' onto '{remote_base_ref}' "
                                    f"('git rebase --onto {remote_base_ref} {base_branch} {current_branch}') before creating the PR."
                                ),
                            }
                        )
                    if remote_commits_behind > 0 and commits_behind == 0:
                        blockers.append(
                            {
                                "code": "REMOTE_BASE_DIVERGED",
                                "message": f"Remote base '{remote_base_ref}' is {remote_commits_behind} commit(s) ahead of '{current_branch}'.",
                                "fix": f"Rebase or merge '{remote_base_ref}' into '{current_branch}', re-run verification, then retry.",
                            }
                        )
                    secret_hits = sorted(set(secret_hits) | set(_scan_added_diff_secrets(repo_root, remote_base_ref)))

            if secret_hits:
                blockers.append(
                    {
                        "code": "SECRET_OR_LOCAL_PATH",
                        "message": f"Detected potential secret or local machine path in diff: {', '.join(secret_hits)}.",
                        "fix": "Remove hardcoded secrets or personal paths and commit the cleanup before shipping.",
                    }
                )

    if mode == "release":
        if not tag:
            blockers.append(
                {
                    "code": "MISSING_TAG",
                    "message": "Release mode requires --tag <vX.Y.Z>.",
                    "fix": "Pass a semantic version tag such as --tag v0.4.0.",
                }
            )
        elif not SEMVER_TAG_RE.match(tag):
            blockers.append(
                {
                    "code": "INVALID_TAG",
                    "message": f"Tag '{tag}' does not match vX.Y.Z format.",
                    "fix": "Use semantic versioning prefixed with 'v' (for example v0.4.0 or v1.2.0-rc.1).",
                }
            )
        elif _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}").returncode == 0:
            blockers.append(
                {
                    "code": "TAG_ALREADY_EXISTS",
                    "message": f"Git tag '{tag}' already exists locally.",
                    "fix": "Choose the next unused semantic version tag.",
                }
            )

    if effective_reviewed_sha:
        rev_verify = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"{effective_reviewed_sha}^{{commit}}")
        if rev_verify.returncode != 0:
            warnings.append(
                f"Reviewed SHA '{effective_reviewed_sha}' could not be resolved as a valid commit; verify the review baseline."
            )
        else:
            resolved_reviewed_sha = rev_verify.stdout.strip()
            anc = _run_git(repo_root, "merge-base", "--is-ancestor", resolved_reviewed_sha, "HEAD")
            if anc.returncode != 0:
                warnings.append(
                    f"Reviewed SHA '{resolved_reviewed_sha[:12]}' is not an ancestor of current HEAD; verify the review baseline."
                )
            else:
                unrev_log = _run_git(repo_root, "log", "--format=%s", f"{resolved_reviewed_sha}..HEAD")
                unreviewed_commits_after_review = [ln for ln in unrev_log.stdout.splitlines() if ln.strip()]
                unrev_count_proc = _run_git(repo_root, "rev-list", "--count", f"{resolved_reviewed_sha}..HEAD")
                unrev_commit_count = int(unrev_count_proc.stdout.strip() or "0") if unrev_count_proc.returncode == 0 else len(unreviewed_commits_after_review)
                unrev_diff = _run_git(repo_root, "diff", "--name-status", f"{resolved_reviewed_sha}..HEAD")
                unreviewed_files_after_review = [ln for ln in unrev_diff.stdout.splitlines() if ln.strip()]
                if unrev_commit_count > 0 or unreviewed_files_after_review:
                    warnings.append(
                        f"Detected {max(unrev_commit_count, len(unreviewed_commits_after_review))} unreviewed commit(s) after reviewed SHA "
                        f"{resolved_reviewed_sha[:12]} touching {len(unreviewed_files_after_review)} file(s); "
                        "consider running an incremental blind review before shipping."
                    )

    changed_files_total = len(changed_files)
    changed_files_truncated = False
    if max_files > 0 and changed_files_total > max_files:
        changed_files = changed_files[:max_files]
        changed_files_truncated = True
        warnings.append(
            f"Changed file list truncated to first {max_files} of {changed_files_total} file(s); "
            "pass --max-files 0 for the full list."
        )

    remote_changed_files_total = len(remote_changed_files)
    remote_changed_files_truncated = False
    if max_files > 0 and remote_changed_files_total > max_files:
        remote_changed_files = remote_changed_files[:max_files]
        remote_changed_files_truncated = True
        warnings.append(
            f"Remote changed file list truncated to first {max_files} of {remote_changed_files_total} file(s); "
            "pass --max-files 0 for the full list."
        )

    remotes = [ln.strip() for ln in _run_git(repo_root, "remote").stdout.splitlines() if ln.strip()]
    if not remotes:
        warnings.append("No Git remote configured; delivery will stay local-only.")

    gh_available = shutil.which("gh") is not None
    if mode in {"release", "pr"} and not gh_available:
        warnings.append("GitHub CLI 'gh' not found; PR or Release creation will fall back to manual output.")

    return {
        "status": "BLOCKED" if blockers else "READY",
        "mode": mode,
        "repo_root": str(repo_root),
        "current_branch": current_branch,
        "base_branch": base_branch or "",
        "base_branch_worktree": base_branch_worktree,
        "head_sha": head_sha,
        "base_sha": base_sha,
        "remote_base_ref": remote_base_ref,
        "remote_base_sha": remote_base_sha,
        "commits_ahead": commits_ahead,
        "commits_behind": commits_behind,
        "local_base_ahead": local_base_ahead,
        "remote_commits_ahead": remote_commits_ahead,
        "stacked_branches": stacked_branches,
        "recommended_strategy": recommended_strategy,
        "changed_files": changed_files,
        "changed_files_total": changed_files_total,
        "changed_files_truncated": changed_files_truncated,
        "remote_changed_files": remote_changed_files,
        "remote_changed_files_total": remote_changed_files_total,
        "remote_changed_files_truncated": remote_changed_files_truncated,
        "commit_subjects": commit_subjects,
        "reviewed_sha": resolved_reviewed_sha,
        "unreviewed_commits_after_review": unreviewed_commits_after_review,
        "unreviewed_files_after_review": unreviewed_files_after_review,
        "version_files": _detect_version_files(repo_root),
        "tag": tag,
        "remotes": remotes,
        "gh_available": gh_available,
        "spec": spec_summary,
        "blockers": blockers,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Preflight checker and post-ship Spec recorder for swarm-ship.")
    ap.add_argument("--cwd", default=".", help="Target repository directory.")
    ap.add_argument("--mode", choices=("merge", "release", "pr"), default="merge", help="Ship mode.")
    ap.add_argument("--base", default=None, help="Explicit base branch name (defaults to auto-detect).")
    ap.add_argument("--tag", default=None, help="Target semantic version tag (required for --mode release).")
    ap.add_argument(
        "--reviewed-sha",
        default=None,
        help="Optional last blind-reviewed commit SHA (overrides --spec reviewed_sha when both are set).",
    )
    ap.add_argument(
        "--spec",
        default=None,
        help="Optional Spec ref (8-char ID, slug, or path) to auto-load latest reviewed_sha and check annotation/draft warnings.",
    )
    ap.add_argument("--spec-root", default="", help="Optional explicit centralized Spec root directory.")
    ap.add_argument("--brain-root", default="", help="Optional explicit AGY brain directory.")
    ap.add_argument(
        "--record-ship",
        action="store_true",
        help="Record completed ship outcome (SHA/tag/PR) back to --spec and exit.",
    )
    ap.add_argument("--shipped", default="", help="Shipped commit SHA, tag, or PR URL for --record-ship.")
    ap.add_argument("--note", default="", help="Concise ship summary note for --record-ship.")
    ap.add_argument("--session-id", default="", help="Override current conversation UUID for --record-ship.")
    ap.add_argument(
        "--max-files",
        type=int,
        default=50,
        help="Maximum changed_files entries to emit before truncating (0 for unlimited; default 50).",
    )
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cwd = Path(args.cwd).resolve()
    spec_root = Path(args.spec_root).expanduser() if args.spec_root.strip() else None
    brain_root = Path(args.brain_root).expanduser() if args.brain_root.strip() else None

    if args.record_ship:
        if not args.spec or not args.spec.strip():
            payload = {
                "error": "missing --spec for --record-ship",
                "fix": "Pass --spec <8-char-id-or-path> alongside --record-ship.",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 2
        if not cwd.is_dir():
            payload = {
                "error": f"directory does not exist: {cwd}",
                "code": "INVALID_CWD",
                "fix": "Pass an existing repository directory for --cwd.",
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 2
        shipped_val = args.shipped.strip() or (args.tag or "").strip()
        branch_val = (args.base or "").strip()
        top = _run_git(cwd, "rev-parse", "--show-toplevel")
        if top.returncode == 0:
            repo_root = Path(top.stdout.strip()).resolve()
            if not shipped_val:
                shipped_val = _run_git(repo_root, "rev-parse", "--short=8", "HEAD").stdout.strip()
            if not branch_val:
                branch_val = _run_git(repo_root, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
        rec_res, rec_err = spec_hub.record_entry(
            ref=args.spec,
            stage="ship",
            branch=branch_val,
            shipped=shipped_val,
            note=args.note,
            session_id=args.session_id.strip() or None,
            spec_root=spec_root,
            brain_root=brain_root,
            cwd=cwd,
        )
        if rec_err is not None:
            print(json.dumps(rec_err, ensure_ascii=False, indent=2))
            return 2
        print(json.dumps(rec_res, ensure_ascii=False, indent=2))
        return 0

    result = preflight_ship(
        cwd,
        mode=args.mode,
        base=args.base,
        tag=args.tag,
        reviewed_sha=args.reviewed_sha,
        max_files=args.max_files,
        spec_ref=args.spec,
        spec_root=spec_root,
        brain_root=brain_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
