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


def _detect_version_files(repo_root: Path) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for rel in VERSION_CANDIDATES:
        path = repo_root / rel
        if not path.is_file():
            continue
        version = ""
        text = path.read_text(encoding="utf-8", errors="replace")
        if rel.endswith(".json"):
            try:
                data = json.loads(text)
                version = str(data.get("version") or "")
            except json.JSONDecodeError:
                version = ""
        elif rel.endswith(".toml"):
            m = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
            version = m.group(1) if m else ""
        else:
            version = text.strip().splitlines()[0].strip() if text.strip() else ""
        found.append({"path": rel, "version": version})
    return found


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
) -> dict:
    blockers: list[dict[str, str]] = []
    warnings: list[str] = []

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
    remote_base_ref = ""
    remote_base_sha = ""
    commits_ahead = 0
    commits_behind = 0
    remote_commits_ahead = 0
    changed_files: list[str] = []
    remote_changed_files: list[str] = []
    commit_subjects: list[str] = []
    recommended_strategy = "squash"

    if base_branch:
        base_sha = _run_git(repo_root, "rev-parse", base_branch).stdout.strip()
        remote_candidate = f"origin/{base_branch}"
        remote_check = _run_git(repo_root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote_candidate}")
        if remote_check.returncode == 0:
            remote_base_ref = remote_candidate
            remote_base_sha = remote_check.stdout.strip()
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
        elif current_branch:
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
                if mode == "pr":
                    base_sync = _run_git(repo_root, "rev-list", "--left-right", "--count", f"{remote_base_ref}...{base_branch}")
                    local_base_ahead = 0
                    if base_sync.returncode == 0:
                        b_parts = base_sync.stdout.strip().split()
                        if len(b_parts) == 2:
                            local_base_ahead = int(b_parts[1])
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
        "head_sha": head_sha,
        "base_sha": base_sha,
        "remote_base_ref": remote_base_ref,
        "remote_base_sha": remote_base_sha,
        "commits_ahead": commits_ahead,
        "commits_behind": commits_behind,
        "remote_commits_ahead": remote_commits_ahead,
        "recommended_strategy": recommended_strategy,
        "changed_files": changed_files,
        "remote_changed_files": remote_changed_files,
        "commit_subjects": commit_subjects,
        "version_files": _detect_version_files(repo_root),
        "tag": tag,
        "remotes": remotes,
        "gh_available": gh_available,
        "blockers": blockers,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Preflight checker for swarm-ship.")
    ap.add_argument("--cwd", default=".", help="Target repository directory.")
    ap.add_argument("--mode", choices=("merge", "release", "pr"), default="merge", help="Ship mode.")
    ap.add_argument("--base", default=None, help="Explicit base branch name (defaults to auto-detect).")
    ap.add_argument("--tag", default=None, help="Target semantic version tag (required for --mode release).")
    args = ap.parse_args()

    result = preflight_ship(Path(args.cwd).resolve(), mode=args.mode, base=args.base, tag=args.tag)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
