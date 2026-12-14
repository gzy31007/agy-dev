#!/usr/bin/env python3
"""Read-only scanner for migrating clean devloop repositories to agy-dev."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

START_MARKER = "<!-- devloop:index:start -->"
END_MARKER = "<!-- devloop:index:end -->"
PRESERVED_NAMES = ("DESIGN.md", "ROADMAP.md", "CODING_STANDARDS.md", "DECISIONS.md", "FEATURE_MAP.md")
DANGLING_RE = re.compile(r"(\.opencode/skills/|loop-review/scripts/|devloop_ops\.py|arch_gate\.py|/loop-[a-z-]+|/hakimi)")
ACTIVE_RE = re.compile(r"\|\s*\[active\]\s*\|")
SUPERSEDED_RE = re.compile(r"\[superseded", re.I)


def fail(code: str, error: str, fix: str, extra: dict | None = None, exit_code: int = 2) -> int:
    """Emit structured self-correcting JSON error and return non-zero exit code."""
    payload = {"status": code, "error": error, "fix": fix}
    if extra:
        payload.update(extra)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


def check_git_clean(cwd: Path) -> tuple[bool, list[str]]:
    """Return (is_git, dirty_lines) for cwd."""
    probe = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if probe.returncode != 0 or probe.stdout.strip().lower() != "true":
        return False, []
    st = subprocess.run(["git", "status", "--porcelain"], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    dirty = [line for line in st.stdout.splitlines() if line.strip()]
    return True, dirty


def inspect_agents_md(cwd: Path) -> tuple[dict, str | None]:
    """Inspect AGENTS.md for devloop marker block and return summary plus optional error."""
    path = cwd / "AGENTS.md"
    if not path.is_file():
        return {"exists": False, "has_markers": False, "action": "none"}, None
    text = path.read_text(encoding="utf-8", errors="replace")
    s_idx, e_idx = text.find(START_MARKER), text.find(END_MARKER)
    if s_idx == -1 and e_idx == -1:
        return {"exists": True, "has_markers": False, "action": "none"}, None
    if s_idx == -1 or e_idx == -1 or e_idx < s_idx:
        return {"exists": True, "has_markers": True, "action": "malformed_markers"}, "Ensure paired devloop markers appear in order in AGENTS.md."
    remaining = (text[:s_idx] + text[e_idx + len(END_MARKER):]).strip()
    action = "delete_file" if not remaining else "strip_markers_only"
    return {"exists": True, "has_markers": True, "action": action, "remaining_lines": len(remaining.splitlines()) if remaining else 0}, None


def inspect_dot_loop(cwd: Path) -> dict:
    """Inspect .loop directory for entries, mode, and docs needing preservation."""
    loop_dir = cwd / ".loop"
    if not loop_dir.is_dir():
        return {"exists": False, "entries": [], "preserved_docs": [], "mode": None}
    entries = sorted(p.name for p in loop_dir.iterdir())
    preserved = [p.relative_to(loop_dir).as_posix() for p in sorted(loop_dir.rglob("*.md")) if p.name in PRESERVED_NAMES]
    mode = None
    cfg = loop_dir / "config.json"
    if cfg.is_file():
        try:
            mode = json.loads(cfg.read_text(encoding="utf-8", errors="replace")).get("mode")
        except json.JSONDecodeError:
            mode = "invalid_json"
    return {"exists": True, "entries": entries, "preserved_docs": preserved, "mode": mode}


def inspect_gitignore(cwd: Path) -> dict:
    """Inspect .gitignore for .loop/ entries and .agents/ ignore rules."""
    path = cwd / ".gitignore"
    if not path.is_file():
        return {"exists": False, "loop_entries": [], "ignores_agents": False, "agents_entries": []}
    loop_entries, agents_entries = [], []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("!"):
            continue
        norm = s.lstrip("/")
        if norm == ".loop" or norm.startswith(".loop/"):
            loop_entries.append({"line": lineno, "text": s})
        if norm == ".agents" or norm.startswith(".agents/"):
            agents_entries.append({"line": lineno, "text": s})
    return {"exists": True, "loop_entries": loop_entries, "ignores_agents": bool(agents_entries), "agents_entries": agents_entries}


def inspect_decisions(cwd: Path) -> dict:
    """Summarize DECISIONS.md active and superseded rows."""
    candidates = [cwd / "DECISIONS.md", cwd / ".loop" / "DECISIONS.md"]
    found = [p for p in candidates if p.is_file()]
    if not found:
        return {"exists": False, "files": [], "active_count": 0, "superseded_count": 0, "active_samples": []}
    active_count = superseded_count = 0
    samples = []
    for path in found:
        rel = path.relative_to(cwd).as_posix()
        in_code = False
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                continue
            if ACTIVE_RE.search(line):
                active_count += 1
                if len(samples) < 40:
                    samples.append({"file": rel, "line": lineno, "snippet": " ".join(line.split())[:120]})
            elif SUPERSEDED_RE.search(line) and line.lstrip().startswith(("|", "20")):
                superseded_count += 1
    return {"exists": True, "files": [p.relative_to(cwd).as_posix() for p in found], "active_count": active_count, "superseded_count": superseded_count, "active_samples": samples}


def inspect_feature_map(cwd: Path) -> dict:
    """Summarize FEATURE_MAP.md structure and invariants section."""
    candidates = [cwd / "FEATURE_MAP.md", cwd / ".loop" / "FEATURE_MAP.md"]
    found = [p for p in candidates if p.is_file()]
    if not found:
        return {"exists": False, "files": [], "headings": [], "has_invariants": False, "table_rows": 0}
    headings, rows = [], 0
    for path in found:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("## "):
                headings.append(s[3:].strip())
            elif s.startswith("| v"):
                rows += 1
    has_inv = any("不变量" in h or "invariant" in h.lower() for h in headings)
    return {"exists": True, "files": [p.relative_to(cwd).as_posix() for p in found], "headings": headings, "has_invariants": has_inv, "table_rows": rows}


def find_dangling_refs(cwd: Path) -> list[dict]:
    """Scan top-level docs for dangling devloop command or script references."""
    targets = [cwd / "AGENTS.md", cwd / "DECISIONS.md", cwd / "FEATURE_MAP.md", cwd / "README.md", cwd / ".loop" / "DECISIONS.md", cwd / ".loop" / "FEATURE_MAP.md"]
    hits, seen = [], set()
    for path in targets:
        if not path.is_file():
            continue
        rel = path.relative_to(cwd).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in DANGLING_RE.finditer(line):
                key = (rel, lineno, m.group(1))
                if key not in seen and len(hits) < 50:
                    seen.add(key)
                    hits.append({"file": rel, "line": lineno, "match": m.group(1)})
    return hits


def inspect_durable_docs(cwd: Path) -> dict:
    """Check durable docs that migration preserves."""
    adr_dir = cwd / "docs" / "adr"
    adrs = sorted(p.name for p in adr_dir.glob("*.md")) if adr_dir.is_dir() else []
    return {
        "DESIGN.md": (cwd / "DESIGN.md").is_file(),
        "docs/ROADMAP.md": (cwd / "docs" / "ROADMAP.md").is_file(),
        "CODING_STANDARDS.md": (cwd / "CODING_STANDARDS.md").is_file(),
        "docs/INVARIANTS.md": (cwd / "docs" / "INVARIANTS.md").is_file(),
        "docs/adr": adrs,
    }


def main() -> int:
    """CLI entrypoint for read-only devloop migration inspection."""
    ap = argparse.ArgumentParser(description="Read-only scan for migrating a devloop repo to agy-dev.")
    ap.add_argument("--cwd", default=".", help="Target repository directory.")
    args = ap.parse_args()
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        return fail("INVALID_CWD", f"Directory not found: {cwd}", "Pass an existing repository path with --cwd <dir>.")
    is_git, dirty = check_git_clean(cwd)
    if dirty:
        return fail("DIRTY_WORKTREE", "Working tree has uncommitted changes.", "Commit, stash, or clean uncommitted changes before migrating.", {"cwd": str(cwd), "dirty_files": dirty[:30]})
    agents, agents_err = inspect_agents_md(cwd)
    if agents_err:
        return fail("MALFORMED_AGENTS_MARKERS", "AGENTS.md contains incomplete or inverted devloop markers.", agents_err, {"cwd": str(cwd), "agents_md": agents})
    report = {
        "status": "READY",
        "cwd": str(cwd),
        "is_git": is_git,
        "agents_md": agents,
        "dot_loop": inspect_dot_loop(cwd),
        "gitignore": inspect_gitignore(cwd),
        "decisions": inspect_decisions(cwd),
        "feature_map": inspect_feature_map(cwd),
        "dangling_refs": find_dangling_refs(cwd),
        "preserved_repo_docs": inspect_durable_docs(cwd),
    }
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
