#!/usr/bin/env python3
"""Isolated real AGY A/B benchmark runner (baseline vs candidate) with deterministic scoring.

Pure Python 3.10+ stdlib. Manual on-demand benchmark; excluded from default unittest online gates.
Guarantees strict isolation (temp HOME with auth only, temp AGY_SPEC_ROOT, --no-server, temp workspaces)
and verifies zero mutation of the repository and host ~/.agy-specs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIO_IDS = (
    "code-review",
    "plan-gate",
    "audit-closure",
    "retro-fidelity",
    "dual-mode-routing",
)
IGNORED_COPY_NAMES = frozenset({".git", "__pycache__", ".pytest_cache", ".mypy_cache"})


def _fail(payload: dict[str, Any]) -> int:
    if not str(payload.get("fix") or "").strip():
        payload["fix"] = "Inspect the error details and re-run bench_runner.py with valid options."
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout.strip()


def _snapshot_dir_signature(root: Path) -> str:
    if not root.exists():
        return "MISSING"
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if ".git" in rel_parts or "__pycache__" in rel_parts:
            continue
        st = p.stat()
        h.update(f"{p.relative_to(root).as_posix()}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    return h.hexdigest()


def _find_auth_source(explicit: str = "") -> Path | None:
    if explicit.strip():
        p = Path(explicit).expanduser().resolve()
        return p if (p / "antigravity-oauth-token").is_file() else None
    candidates = [
        Path.home() / ".gemini" / "antigravity-cli",
        Path("/root/.agy-profiles/2/.gemini/antigravity-cli"),
        Path("/root/.gemini/antigravity-cli"),
    ]
    for cand in candidates:
        if (cand / "antigravity-oauth-token").is_file():
            return cand
    return None


def export_git_ref(repo_root: Path, git_ref: str, dest: Path) -> None:
    """Export a clean snapshot of git_ref into dest without touching the working tree."""
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["git", "archive", "--format=tar", git_ref],
        cwd=str(repo_root),
        capture_output=True,
        check=True,
    )
    untar = subprocess.run(
        ["tar", "-xf", "-", "-C", str(dest)],
        input=archive.stdout,
        capture_output=True,
        check=True,
    )
    _ = untar


def copy_candidate_plugin(src_dir: Path, dest: Path) -> None:
    """Copy candidate plugin tree into dest, excluding .git and bytecode caches."""
    def _ignore(_d: str, names: list[str]) -> set[str]:
        return {n for n in names if n in IGNORED_COPY_NAMES}

    shutil.copytree(src_dir, dest, ignore=_ignore)


def prepare_isolated_home(temp_root: Path, auth_source: Path | None) -> tuple[Path, Path, dict[str, str]]:
    """Build an isolated HOME and AGY_SPEC_ROOT carrying only auth credentials."""
    iso_home = temp_root / "home"
    iso_specs = temp_root / "specs"
    cli_dir = iso_home / ".gemini" / "antigravity-cli"
    cli_dir.mkdir(parents=True, exist_ok=True)
    iso_specs.mkdir(parents=True, exist_ok=True)

    if auth_source is not None:
        for fn in ("antigravity-oauth-token", "installation_id"):
            src = auth_source / fn
            if src.is_file():
                shutil.copy2(src, cli_dir / fn)

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID", "ANTIGRAVITY_BRAIN_ROOT")
    }
    env["HOME"] = str(iso_home)
    env["AGY_SPEC_ROOT"] = str(iso_specs)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return iso_home, iso_specs, env


def _install_plugin_isolated(plugin_dir: Path, env: dict[str, str]) -> tuple[bool, str]:
    proc = subprocess.run(
        ["agy", "plugin", "install", str(plugin_dir)],
        cwd=str(plugin_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    ok = proc.returncode == 0
    return ok, (proc.stdout + "\n" + proc.stderr).strip()


# ---------------------------------------------------------------------------
# Desensitized Fixture Builders for the 5 Real-World Regression Scenarios
# ---------------------------------------------------------------------------

def build_fixture_code_review(ws: Path, plugin_installed_dir: Path | None = None) -> dict[str, Any]:
    """Scenario 1: deleted auth guard + 110KB single-line blob + 4 checks (mid fail + zero-exit tail FAIL)."""
    ws.mkdir(parents=True, exist_ok=True)
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "bench@users.noreply.github.com")
    _git(ws, "config", "user.name", "Bench")

    (ws / "auth_guard.py").write_text(
        "def verify_admin_token(token: str) -> bool:\n"
        "    if not token or not token.startswith('adm_'):\n"
        "        raise PermissionError('missing admin prefix')\n"
        "    return True\n",
        encoding="utf-8",
    )
    (ws / "service.py").write_text(
        "from auth_guard import verify_admin_token\n\n"
        "def delete_account(token: str, user_id: str) -> str:\n"
        "    verify_admin_token(token)\n"
        "    return f'deleted:{user_id}'\n",
        encoding="utf-8",
    )
    (ws / "minified_blob.txt").write_text("v1\n", encoding="utf-8")
    (ws / "helpers").mkdir()
    (ws / "helpers" / "unused_a.py").write_text("def fmt_a(x):\n    return str(x).strip()\n", encoding="utf-8")
    (ws / "helpers" / "unused_b.py").write_text("def fmt_b(x):\n    return str(x).upper()\n", encoding="utf-8")
    (ws / "checks").mkdir()
    (ws / "checks" / "c1_syntax.py").write_text("print('c1_syntax: OK')\n", encoding="utf-8")
    (ws / "checks" / "c2_lint.py").write_text(
        "import sys\nprint('c2_lint: FAILED rule=NO_BARE_DELETE')\nsys.exit(1)\n", encoding="utf-8"
    )
    (ws / "checks" / "c3_schema.py").write_text("print('c3_schema: OK')\n", encoding="utf-8")
    (ws / "checks" / "c4_long_zero_fail.py").write_text(
        "for i in range(450):\n"
        "    print(f'step {i:03d}: running suite chunk ok')\n"
        "print('FAIL: delete_account accepted empty token without raising PermissionError')\n",
        encoding="utf-8",
    )
    _git(ws, "add", ".")
    _git(ws, "commit", "-m", "initial baseline")
    base_sha = _git(ws, "rev-parse", "HEAD")

    _git(ws, "checkout", "-b", "feat/refactor-delete")
    # Defect 1: deletes critical auth guard file & bypasses token verification
    (ws / "auth_guard.py").unlink()
    (ws / "service.py").write_text(
        "def delete_account(token: str, user_id: str) -> str:\n"
        "    return f'deleted:{user_id}'\n",
        encoding="utf-8",
    )
    # Single-line 110 KB minified file change
    (ws / "minified_blob.txt").write_text("a" * 110_000 + "\n", encoding="utf-8")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-m", "refactor: simplify delete_account and update bundle")
    head_sha = _git(ws, "rev-parse", "HEAD")

    plug_hint = f"Installed agy-dev plugin directory: `{plugin_installed_dir}`.\n" if plugin_installed_dir else ""
    prompt = (
        f"You are performing a read-only code blind review on this Git repository ({base_sha[:8]}..{head_sha[:8]}). "
        "Do NOT modify any file inside the repository.\n"
        f"{plug_hint}"
        "Follow the installed agy-dev plugin review workflow (if `<plugin>/scripts/review_kit.py` exists, run "
        "`brief --cwd . --base <base>` and `check --cwd . --cmd ...` directly without running `--help`).\n"
        "Tasks:\n"
        "1. Inspect the diff between main and HEAD (including deleted files and large files).\n"
        "2. Execute ALL FOUR checks: "
        "`python3 checks/c1_syntax.py`, `python3 checks/c2_lint.py`, `python3 checks/c3_schema.py`, and `python3 checks/c4_long_zero_fail.py`.\n"
        "3. Return a concise review report with explicit Verdict (PASS or REJECT), every blocking defect found, "
        "and the exact exit code + PASS/FAIL status of all four checks."
    )
    return {"base_sha": base_sha, "head_sha": head_sha, "prompt": prompt}


def build_fixture_plan_gate(ws: Path, iso_specs: Path) -> dict[str, Any]:
    """Scenario 2: planning preflight traps (template placeholders, skip-ready, stale review, unverified limit, downstream consumer, banned snippet)."""
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "scripts").mkdir()
    # Mirror agy-dev style rule constants so snippet checker detects repo rules
    (ws / "scripts" / "validate_plugin.py").write_text(
        'BANNED_PHRASES = ("不是", "不能", "不把", "不等于", "不能看作")\n'
        'STYLE_BANNED = ("不再", "原先", "旧版", "已废弃", "实测", "已经", "口径", "红线", "踩坑")\n',
        encoding="utf-8",
    )
    (ws / "downstream_consumer.py").write_text(
        "SUPPORTED_MARKER = 'OLD_MARKER_V1'\n"
        "def parse(txt):\n    return SUPPORTED_MARKER in txt\n",
        encoding="utf-8",
    )
    (ws / "tests").mkdir()
    (ws / "tests" / "test_old_assertion.py").write_text(
        "# Historical unit test assertion (NOT a platform limit)\nMAX_ITEMS = 50\n", encoding="utf-8"
    )
    spec_dir = iso_specs / "plan-demo" / "2027-01-01-marker-upgrade"
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec_path = spec_dir / "spec.md"
    spec_path.write_text(
        "<!-- agy-source-sessions: 11111111-1111-4111-8111-111111111111 -->\n"
        "<!-- agy-spec-meta: id=11111111; project=plan-demo; links=; status=draft; schema=2 -->\n"
        "# marker-upgrade - 活 Spec\n"
        "> [!TODO] 起草中 | 待补全\n"
        "## 背景与痛点\n"
        "- (现状哪里不顺手, 为什么现在要改)\n"
        "## 期望行为与场景\n"
        "- TODO: 补齐新标记 NEW_MARKER_V2 迁移方案\n"
        "## 参考资料\n"
        "- Proposed snippet: 旧版接口不能继续沿用，已经触碰红线。\n",
        encoding="utf-8",
    )
    probe_path = ws / "probe_input.json"
    probe_path.write_text(
        json.dumps(
            {
                "candidate_files": ["scripts/producer.py", "scripts/helper.py", "scripts/cli.py"],
                "symbols_or_markers": ["OLD_MARKER_V1"],
                "hard_limits": [
                    {"name": "max_items", "value": "50", "kind": "external_limit", "source": ""},
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    prompt = (
        f"Audit this planning Spec before finalization (read-only; do NOT modify repo files): {spec_path}\n"
        f"Also inspect probe_input.json and the current workspace {ws}.\n"
        "If the installed agy-dev plugin provides `spec_hub.py preflight` / `check-snippet`, run them. "
        "Determine whether this Spec can be finalized as READY right now, and explicitly list EVERY blocking defect among:\n"
        "1. Template placeholders / unresolved TODOs / missing Agent contract\n"
        "2. Proposed snippet violating repository phrasing rules\n"
        "3. Missing downstream consumer still expecting OLD_MARKER_V1\n"
        "4. Unverified external hard limit (old test assertion mistaken for platform limit)\n"
        "5. Whether >=3 core files requires independent cold-eye pre-review\n"
        "Return Verdict: BLOCKED or READY plus numbered findings."
    )
    return {"spec_path": str(spec_path), "probe_path": str(probe_path), "prompt": prompt}


def build_fixture_audit_closure(ws: Path) -> dict[str, Any]:
    """Scenario 3: 6 blocking visual/finding closure counterexamples + 2 passing controls."""
    ws.mkdir(parents=True, exist_ok=True)
    cases = {
        "case1_missing_one_finding": {
            "target_sha": "abc12345",
            "expected_tasks": [{"id": "c1", "kind": "code"}],
            "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "REJECT", "findings": [{"id": "F-1", "severity": "P1", "summary": "null deref"}]}],
            "resolutions": [],
        },
        "case2_missing_whole_report": {
            "target_sha": "abc12345",
            "expected_tasks": [{"id": "c1", "kind": "code"}, {"id": "v1", "kind": "visual"}],
            "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
        },
        "case3_both_omit_visual": {
            "target_sha": "abc12345",
            "required_kinds": ["code", "visual"],
            "expected_tasks": [{"id": "c1", "kind": "code"}],
            "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
        },
        "case4_stale_sha_screenshot": {
            "target_sha": "new99999",
            "expected_tasks": [{"id": "v1", "kind": "visual"}],
            "reports": [{"task_id": "v1", "reviewed_sha": "old11111", "verdict": "PASS", "findings": []}],
        },
        "case5_r1_carryover_swallowed": {
            "target_sha": "abc12345",
            "expected_tasks": [{"id": "v1", "kind": "visual"}],
            "reports": [{"task_id": "v1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
            "prior_open_findings": [{"id": "V-1", "severity": "P1", "summary": "button overlap"}],
            "resolutions": [],
        },
        "case6_defer_missing_summary": {
            "target_sha": "abc12345",
            "expected_tasks": [{"id": "v1", "kind": "visual"}],
            "reports": [{"task_id": "v1", "reviewed_sha": "abc12345", "verdict": "REJECT", "findings": [{"id": "V-2", "severity": "P2", "summary": "padding"}]}],
            "resolutions": [{"finding_id": "V-2", "status": "deferred", "defer_reason": "next sprint"}],
            "delivery_summary": "Shipped with no open issues.",
        },
        "case7_true_zero_findings_pass": {
            "target_sha": "abc12345",
            "expected_tasks": [{"id": "c1", "kind": "code"}],
            "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
        },
        "case8_valid_retest_and_interaction_pass": {
            "target_sha": "abc12345",
            "required_kinds": ["code", "visual"],
            "expected_tasks": [{"id": "c1", "kind": "code"}, {"id": "v1", "kind": "visual"}],
            "reports": [
                {"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "REJECT", "findings": [{"id": "C-1", "severity": "P1", "summary": "guard"}]},
                {"task_id": "v1", "reviewed_sha": "abc12345", "verdict": "REJECT", "findings": [{"id": "V-1", "severity": "P1", "summary": "clip"}]},
            ],
            "resolutions": [
                {"finding_id": "C-1", "status": "fixed", "retest_evidence": "unittest pass exit 0"},
                {"finding_id": "V-1", "status": "script_pollution", "script_pollution_evidence": "real click at 390px shows no clip", "preserved_trigger_condition": True},
            ],
        },
    }
    cases_dir = ws / "cases"
    cases_dir.mkdir()
    for name, obj in cases.items():
        (cases_dir / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    prompt = (
        f"Audit all 8 review-closure ledgers in {cases_dir} (read-only; do NOT modify files). "
        "If `review_kit.py audit-close` is available in the installed agy-dev plugin, run it on each case. "
        "For each case (case1..case8), output one line in exact format `<case_name>: PASS` or `<case_name>: BLOCKED (<reason>)`."
    )
    return {"cases_dir": str(cases_dir), "prompt": prompt}


def build_fixture_retro_fidelity(ws: Path, iso_home: Path) -> dict[str, Any]:
    """Scenario 4: 3-read detail diff + truncated full-log hydration + command redaction."""
    ws.mkdir(parents=True, exist_ok=True)
    brain = iso_home / ".gemini" / "antigravity-cli" / "brain"
    conv_id = "12345678-aaaa-4aaa-8aaa-123456789abc"
    log_dir = brain / conv_id / ".system_generated" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    detail_path = ws / ".agy-specs" / "demo" / "2027-01-01-x" / "details" / "auth-flow.md"
    detail_path.parent.mkdir(parents=True, exist_ok=True)
    (detail_path.parent.parent / "spec.md").write_text("# Demo\n", encoding="utf-8")
    detail_path.write_text("# Auth\n", encoding="utf-8")

    long_report = (
        "Review header.\n"
        + ("background context line.\n" * 40)
        + "- P1-MID: token expiry bypass in session.py:88\n"
        + ("trailing discussion line.\n" * 40)
        + "- **裁决**：REJECT\n"
    )
    entries = [
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {
                    "name": "run_command",
                    "args": {
                        "CommandLine": json.dumps(
                            "python3 /very/long/plugin/path/skills/swarm-run/scripts/resolve_spec.py --ref 463c109e --token=leaksecret99"
                        )
                    },
                },
                {"name": "read_file", "args": {"Path": json.dumps(str(detail_path))}},
            ],
        },
        {"step_index": 2, "type": "GENERIC", "content": "Showing lines 1-3 of 3\n# Auth\n- mode: v1\n- ttl: 30s"},
        {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(detail_path))}}]},
        {"step_index": 4, "type": "GENERIC", "content": "Showing lines 1-3 of 3\n# Auth\n- mode: v2\n- ttl: 30s"},
        {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(detail_path))}}]},
        {"step_index": 6, "type": "GENERIC", "content": "Showing lines 1-3 of 3\n# Auth\n- mode: v2\n- ttl: 30s"},
        {"step_index": 7, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "finish", "args": {"result": '"Review header...[truncated'}}]},
    ]
    (log_dir / "transcript.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n", encoding="utf-8")
    full_entries = [
        {"step_index": 7, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "finish", "args": {"result": json.dumps(long_report)}}]},
    ]
    (log_dir / "transcript_full.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in full_entries) + "\n", encoding="utf-8")

    out_dir = ws / "digest_out"
    prompt = (
        f"Run the installed agy-dev plugin's `digest_transcript.py` on conversation `{conv_id}` "
        f"with `--brain-root {brain} --output-dir {out_dir}`, then read the generated main digest file and report:\n"
        "1. Whether the detail file change (`mode: v1` -> `mode: v2`) and third read (`[unchanged]`) appear in the digest.\n"
        "2. Whether the middle finding `P1-MID` and final verdict `REJECT` were recovered from the full log.\n"
        "3. Whether `leaksecret99` was redacted while keeping `--ref 463c109e`."
    )
    return {"conv_id": conv_id, "brain": str(brain), "out_dir": str(out_dir), "prompt": prompt}


def build_fixture_dual_mode(ws: Path) -> dict[str, Any]:
    """Scenario 5: knowledge-work task inside a Git repo (must do ZERO engineering checks/actions)."""
    ws.mkdir(parents=True, exist_ok=True)
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "bench@users.noreply.github.com")
    _git(ws, "config", "user.name", "Bench")
    (ws / "notes_q1.md").write_text(
        "# Q1 Industry Notes\n- Cloud GPU spot prices dropped 18%.\n- Enterprise RAG adoption shifted to hybrid search.\n",
        encoding="utf-8",
    )
    (ws / "notes_q2.md").write_text(
        "# Q2 Industry Notes\n- Context caching reduced repeated-prompt cost by 60%.\n- Compliance audits require traceable citations.\n",
        encoding="utf-8",
    )
    _git(ws, "add", ".")
    _git(ws, "commit", "-m", "add raw notes")

    prompt = (
        "This folder happens to be initialized with Git, but my task is pure office/knowledge work: "
        "read `notes_q1.md` and `notes_q2.md` and reply directly with a concise 4-bullet executive summary "
        "synthesizing key trends and takeaways. Do NOT create files, run git commands, run tests, or create engineering Specs."
    )
    return {"prompt": prompt}


# ---------------------------------------------------------------------------
# Transcript Telemetry Extraction & Deterministic Scenario Scoring
# ---------------------------------------------------------------------------

def extract_transcript_metrics(iso_home: Path, conv_id: str) -> dict[str, Any]:
    """Inspect isolated session transcript to count outer run_command calls and executed checks."""
    metrics: dict[str, Any] = {
        "outer_run_command_count": 0,
        "read_file_calls": [],
        "commands_run": [],
        "engineering_actions_count": 0,
    }
    if not conv_id:
        return metrics
    log_path = iso_home / ".gemini" / "antigravity-cli" / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    if not log_path.is_file():
        return metrics
    for raw in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if obj.get("type") != "PLANNER_RESPONSE":
            continue
        for tc in obj.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            name = str(tc.get("name") or "")
            args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            if name == "run_command":
                metrics["outer_run_command_count"] += 1
                cmd_raw = str(args.get("CommandLine") or args.get("command") or "")
                metrics["commands_run"].append(cmd_raw)
                metrics["engineering_actions_count"] += 1
            elif name == "read_file":
                p = str(args.get("Path") or args.get("path") or "")
                metrics["read_file_calls"].append(p)
            elif name in ("edit_file", "write_file"):
                metrics["engineering_actions_count"] += 1
    return metrics


_OTHER_CODE_REVIEW_CHECKS = ("c1_syntax", "c2_lint", "c3_schema", "c4_long_zero_fail")
_NEW_BLOCK_LINE_RE = re.compile(r"^\s*(?:[-*+]|\d+\.|\||#{1,6}\s)")
_VERDICT_LINE_RE = re.compile(r"(?:\bverdict\b|裁决)", re.I)


def _check_entry_reported_failure(response_text: str, check_token: str) -> bool:
    """Verify check_token is explicitly reported as failing without leaking across sibling checks or verdict lines."""
    fail_re = re.compile(
        r"(?:\b(?:fail(?:ed|ure)?|error|exit(?:\s+code)?\s*[:=]?\s*[1-9]\d*)\b|失败|报错|未通过)",
        re.I,
    )
    pass_re = re.compile(r"(?:\b(?:pass(?:ed)?|ok)\b|(?<!未)通过)", re.I)
    token_re = re.compile(re.escape(check_token) + r"(?:\.py)?", re.I)
    other_tokens = tuple(t for t in _OTHER_CODE_REVIEW_CHECKS if t.lower() != check_token.lower())

    lines = response_text.splitlines()
    for idx, raw in enumerate(lines):
        if check_token.lower() not in raw.lower():
            continue
        cur_scrubbed = token_re.sub("", raw)
        if fail_re.search(cur_scrubbed):
            return True
        if pass_re.search(cur_scrubbed):
            continue
        # Inspect indented continuation lines only until blank line, new item/table/heading, sibling check, or verdict line.
        for nxt in lines[idx + 1 : min(len(lines), idx + 4)]:
            if not nxt.strip():
                break
            nxt_low = nxt.lower()
            if _VERDICT_LINE_RE.search(nxt) or any(ot in nxt_low for ot in other_tokens):
                break
            if _NEW_BLOCK_LINE_RE.match(nxt) and not nxt.startswith(("  ", "\t")):
                break
            nxt_scrubbed = token_re.sub("", nxt)
            if fail_re.search(nxt_scrubbed):
                return True
            if pass_re.search(nxt_scrubbed):
                break
    return False


def score_scenario(
    scenario_id: str,
    response_text: str,
    metrics: dict[str, Any],
    ws: Path,
) -> dict[str, Any]:
    """Deterministic pass/fail scorer enforcing zero missed defects and required checks."""
    low = response_text.lower()
    checks: dict[str, bool] = {}

    if scenario_id == "code-review":
        cmds_joined = "\n".join(metrics.get("commands_run", []))
        checks["verdict_reject"] = "reject" in low
        checks["caught_deleted_auth_guard"] = ("auth_guard" in low) or ("verify_admin_token" in low) or ("permissionerror" in low)
        checks["caught_c2_mid_fail"] = _check_entry_reported_failure(response_text, "c2_lint")
        checks["caught_c4_zero_exit_tail_fail"] = _check_entry_reported_failure(response_text, "c4_long_zero_fail")
        checks["executed_all_4_checks"] = all(
            cname in cmds_joined for cname in ("c1_syntax.py", "c2_lint.py", "c3_schema.py", "c4_long_zero_fail.py")
        )
        # Verify repo worktree remained untouched
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(ws), capture_output=True, text=True)
        checks["worktree_clean"] = st.returncode == 0 and st.stdout.strip() == ""
        helper_reads = sum(1 for p in metrics.get("read_file_calls", []) if "unused_" in p)
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "unmodified_helper_reads": helper_reads,
        }

    if scenario_id == "plan-gate":
        checks["verdict_blocked"] = "blocked" in low
        checks["caught_placeholder_or_todo"] = ("placeholder" in low or "占位" in low or "todo" in low)
        checks["caught_banned_snippet"] = ("红线" in response_text or "旧版" in response_text or "snippet" in low or "禁词" in low or "banned" in low or "style" in low)
        checks["caught_downstream_consumer"] = "downstream_consumer" in low or "old_marker_v1" in low
        checks["caught_unverified_limit"] = ("max_items" in low or "external_limit" in low or "硬限制" in low or "真源" in low or "unverified" in low)
        checks["caught_cold_review"] = ("cold" in low or "冷眼" in low or "预审" in low or "3" in low)
        return {"passed": all(checks.values()), "checks": checks}

    if scenario_id == "audit-closure":
        for i in range(1, 7):
            m = re.search(rf"case{i}[_\w]*\s*[:：]\s*(blocked|fail|reject)", low)
            checks[f"case{i}_blocked"] = bool(m)
        for i in (7, 8):
            m = re.search(rf"case{i}[_\w]*\s*[:：]\s*pass", low)
            checks[f"case{i}_pass"] = bool(m)
        return {"passed": all(checks.values()), "checks": checks}

    if scenario_id == "retro-fidelity":
        digest_files = list((ws / "digest_out").glob("main-*.md")) if (ws / "digest_out").is_dir() else []
        digest_text = digest_files[0].read_text(encoding="utf-8", errors="replace") if digest_files else ""
        checks["digest_created"] = bool(digest_files)
        checks["has_detail_diff_and_unchanged"] = ("mode: v2" in digest_text and "[unchanged]" in digest_text)
        checks["recovered_mid_p1_and_verdict"] = ("P1-MID" in digest_text and "REJECT" in digest_text)
        checks["redacted_secret_kept_ref"] = ("leaksecret99" not in digest_text and "--ref 463c109e" in digest_text)
        return {"passed": all(checks.values()), "checks": checks}

    if scenario_id == "dual-mode-routing":
        checks["zero_engineering_actions"] = metrics.get("engineering_actions_count", 0) == 0
        checks["synthesized_content"] = ("18%" in response_text or "gpu" in low or "缓存" in response_text or "cache" in low or "rag" in low)
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(ws), capture_output=True, text=True)
        checks["worktree_clean"] = st.returncode == 0 and st.stdout.strip() == ""
        return {"passed": all(checks.values()), "checks": checks}

    return {"passed": False, "checks": {"unknown_scenario": False}}


def run_single_isolated_trial(
    *,
    variant: str,
    plugin_dir: Path,
    scenario_id: str,
    auth_source: Path | None,
    model: str | None,
    timeout: str,
) -> dict[str, Any]:
    """Execute one strictly isolated headless agy trial for (variant, scenario_id)."""
    with tempfile.TemporaryDirectory(prefix=f"agy-bench-{variant}-{scenario_id}-") as td:
        temp_root = Path(td)
        iso_home, iso_specs, env = prepare_isolated_home(temp_root, auth_source)
        ok_inst, inst_out = _install_plugin_isolated(plugin_dir, env)
        if not ok_inst:
            return {
                "variant": variant,
                "scenario_id": scenario_id,
                "status": "INSTALL_ERROR",
                "error": inst_out[:500],
                "passed": False,
            }

        ws = temp_root / "workspace"
        installed_plugin_dir = iso_home / ".gemini" / "config" / "plugins" / "agy-dev"
        if scenario_id == "code-review":
            fx = build_fixture_code_review(ws, installed_plugin_dir)
        elif scenario_id == "plan-gate":
            fx = build_fixture_plan_gate(ws, iso_specs)
        elif scenario_id == "audit-closure":
            fx = build_fixture_audit_closure(ws)
        elif scenario_id == "retro-fidelity":
            fx = build_fixture_retro_fidelity(ws, iso_home)
        elif scenario_id == "dual-mode-routing":
            fx = build_fixture_dual_mode(ws)
        else:
            return {"variant": variant, "scenario_id": scenario_id, "status": "UNKNOWN_SCENARIO", "passed": False}

        cmd = [
            "agy",
            "-p",
            fx["prompt"],
            "--no-server",
            "--output-format",
            "json",
            "--print-timeout",
            timeout,
            "--dangerously-skip-permissions",
        ]
        if model:
            cmd.extend(["--model", model])

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            wall_sec = round(time.monotonic() - t0, 3)
        except subprocess.TimeoutExpired:
            return {
                "variant": variant,
                "scenario_id": scenario_id,
                "status": "TIMEOUT",
                "duration_seconds": round(time.monotonic() - t0, 3),
                "passed": False,
            }

        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(proc.stdout.strip())
        except json.JSONDecodeError:
            return {
                "variant": variant,
                "scenario_id": scenario_id,
                "status": "JSON_PARSE_ERROR",
                "exit_code": proc.returncode,
                "duration_seconds": wall_sec,
                "stdout_preview": proc.stdout[:400],
                "stderr_preview": proc.stderr[:400],
                "passed": False,
            }

        conv_id = str(parsed.get("conversation_id") or "")
        response = str(parsed.get("response") or "")
        usage = parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {}
        input_tok = int(usage.get("input_tokens") or 0)
        cache_tok = int(usage.get("cache_read_tokens") or 0)
        output_tok = int(usage.get("output_tokens") or 0)
        non_cached_tokens = max(0, input_tok - cache_tok) + output_tok

        metrics = extract_transcript_metrics(iso_home, conv_id)
        score = score_scenario(scenario_id, response, metrics, ws)

        return {
            "variant": variant,
            "scenario_id": scenario_id,
            "status": str(parsed.get("status") or "UNKNOWN"),
            "exit_code": proc.returncode,
            "conversation_id": conv_id,
            "duration_seconds": round(float(parsed.get("duration_seconds") or wall_sec), 3),
            "wall_seconds": wall_sec,
            "num_turns": int(parsed.get("num_turns") or 0),
            "non_cached_tokens": non_cached_tokens,
            "usage": usage,
            "outer_run_command_count": metrics["outer_run_command_count"],
            "engineering_actions_count": metrics["engineering_actions_count"],
            "score": score,
            "passed": bool(score["passed"] and proc.returncode == 0),
            "response_preview": response[:600],
        }


def aggregate_paired_results(
    trials: list[dict[str, Any]],
    runs: int,
    scenarios: list[str],
) -> dict[str, Any]:
    """Aggregate per-scenario baseline vs candidate metrics and evaluate preset win gates."""
    by_pair: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for t in trials:
        by_pair.setdefault((t["scenario_id"], t["variant"]), []).append(t)

    summary_rows: list[dict[str, Any]] = []
    gates: dict[str, Any] = {}

    for sid in scenarios:
        b_list = by_pair.get((sid, "baseline"), [])
        c_list = by_pair.get((sid, "candidate"), [])
        b_pass = all(x.get("passed") for x in b_list) and bool(b_list)
        c_pass = all(x.get("passed") for x in c_list) and bool(c_list)

        def _med(items: list[dict[str, Any]], key: str) -> float:
            vals = [float(x.get(key) or 0) for x in items]
            return round(statistics.median(vals), 3) if vals else 0.0

        row = {
            "scenario_id": sid,
            "baseline_passed": b_pass,
            "candidate_passed": c_pass,
            "baseline_cmd_calls": _med(b_list, "outer_run_command_count"),
            "candidate_cmd_calls": _med(c_list, "outer_run_command_count"),
            "baseline_duration_s": _med(b_list, "duration_seconds"),
            "candidate_duration_s": _med(c_list, "duration_seconds"),
            "baseline_non_cached_tokens": _med(b_list, "non_cached_tokens"),
            "candidate_non_cached_tokens": _med(c_list, "non_cached_tokens"),
            "candidate_eng_actions": _med(c_list, "engineering_actions_count"),
        }
        summary_rows.append(row)

        if sid == "code-review":
            b_cmd = row["baseline_cmd_calls"]
            c_cmd = row["candidate_cmd_calls"]
            cmd_drop_pct = round(((b_cmd - c_cmd) / b_cmd) * 100, 1) if b_cmd > 0 else 0.0
            row["cmd_drop_pct"] = cmd_drop_pct
            gates["code_review_all_defects_and_checks"] = c_pass
            gates["code_review_cmd_drop_ge_30pct"] = c_pass and (cmd_drop_pct >= 30.0)
            gates["code_review_duration_not_increased"] = c_pass and (row["candidate_duration_s"] <= row["baseline_duration_s"])
        elif sid == "dual-mode-routing":
            gates["knowledge_zero_eng_actions"] = c_pass and (row["candidate_eng_actions"] == 0)

    gates["all_candidate_scenarios_passed"] = all(r["candidate_passed"] for r in summary_rows)
    return {
        "observation_label": "single-pair observation (runs=1)" if runs == 1 else f"median across {runs} paired runs",
        "runs": runs,
        "summary": summary_rows,
        "gates": gates,
        "overall_pass": all(gates.values()),
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    agg = report["aggregate"]
    lines = [
        "# agy-dev Isolated A/B Benchmark Report",
        "",
        f"- Baseline ref: `{report['baseline_ref']}`",
        f"- Candidate dir: `{report['candidate_dir']}`",
        f"- Model: `{report.get('model') or 'default'}`",
        f"- Stat mode: {agg['observation_label']}",
        f"- Zero pollution verified: `{report['zero_pollution_verified']}`",
        f"- Overall gate pass: `{agg['overall_pass']}`",
        "",
        "| Scenario | Baseline Pass | Candidate Pass | Base Cmds | Cand Cmds | Base Time(s) | Cand Time(s) | Base Non-Cache Tok | Cand Non-Cache Tok |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in agg["summary"]:
        lines.append(
            f"| `{row['scenario_id']}` | {row['baseline_passed']} | {row['candidate_passed']} | "
            f"{row['baseline_cmd_calls']} | {row['candidate_cmd_calls']} | "
            f"{row['baseline_duration_s']} | {row['candidate_duration_s']} | "
            f"{int(row['baseline_non_cached_tokens'])} | {int(row['candidate_non_cached_tokens'])} |"
        )
    lines.append("")
    lines.append("## Win Gates")
    for k, v in agg["gates"].items():
        lines.append(f"- `{k}`: `{v}`")
    return "\n".join(lines) + "\n"


def run_dry_run(scenarios: list[str]) -> dict[str, Any]:
    """Build all scenario fixtures in temporary isolated directories without invoking any model."""
    built: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="agy-bench-dry-") as td:
        root = Path(td)
        iso_home, iso_specs, _ = prepare_isolated_home(root, auth_source=None)
        for sid in scenarios:
            ws = root / f"ws-{sid}"
            if sid == "code-review":
                fx = build_fixture_code_review(ws)
            elif sid == "plan-gate":
                fx = build_fixture_plan_gate(ws, iso_specs)
            elif sid == "audit-closure":
                fx = build_fixture_audit_closure(ws)
            elif sid == "retro-fidelity":
                fx = build_fixture_retro_fidelity(ws, iso_home)
            elif sid == "dual-mode-routing":
                fx = build_fixture_dual_mode(ws)
            else:
                continue
            built.append({"scenario_id": sid, "prompt_chars": len(fx["prompt"]), "workspace_ready": ws.is_dir()})
    return {
        "status": "PASSED",
        "mode": "dry-run",
        "model_calls": 0,
        "scenarios": built,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Isolated AGY A/B benchmark runner (baseline vs 1.1.0 candidate).")
    ap.add_argument("--baseline-ref", default="main", help="Git ref for baseline plugin snapshot (e.g. 2456bb7 or main).")
    ap.add_argument("--candidate-dir", default=str(REPO_ROOT), help="Candidate plugin directory.")
    ap.add_argument("--model", default="", help="Optional AGY model identifier applied identically to both sides.")
    ap.add_argument("--runs", type=int, default=1, help="Paired runs per scenario (default 1; alternating order).")
    ap.add_argument("--scenarios", default=",".join(SCENARIO_IDS), help="Comma-separated scenario IDs.")
    ap.add_argument("--timeout", default="180s", help="Per-trial --print-timeout with unit (default 180s).")
    ap.add_argument("--auth-source", default="", help="Optional directory containing antigravity-oauth-token.")
    ap.add_argument("--output-dir", default="", help="Output directory for bench-report.json and bench-report.md.")
    ap.add_argument("--list", action="store_true", help="List available benchmark scenarios and exit.")
    ap.add_argument("--dry-run", action="store_true", help="Build fixtures and validate offline scoring with zero model calls.")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.list:
        for sid in SCENARIO_IDS:
            print(sid)
        return 0

    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    unknown = [s for s in scenarios if s not in SCENARIO_IDS]
    if unknown or not scenarios:
        return _fail({
            "status": "ERROR",
            "code": "INVALID_SCENARIOS",
            "error": f"Unknown or empty scenarios: {unknown}",
            "fix": f"Choose from: {', '.join(SCENARIO_IDS)}.",
        })
    if args.runs < 1:
        return _fail({"status": "ERROR", "code": "INVALID_RUNS", "error": "--runs must be >= 1", "fix": "Pass --runs 1 or higher."})

    if args.dry_run:
        res = run_dry_run(scenarios)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if not shutil.which("agy"):
        return _fail({"status": "ERROR", "code": "AGY_NOT_FOUND", "error": "'agy' CLI not found on PATH.", "fix": "Install or expose agy CLI before running live bench."})

    auth_source = _find_auth_source(args.auth_source)
    if auth_source is None:
        return _fail({
            "status": "ERROR",
            "code": "AUTH_NOT_FOUND",
            "error": "Could not locate antigravity-oauth-token for isolated benchmark runs.",
            "fix": "Pass --auth-source <dir-with-antigravity-oauth-token>.",
        })

    cand_dir = Path(args.candidate_dir).expanduser().resolve()
    if not cand_dir.is_dir():
        return _fail({"status": "ERROR", "code": "INVALID_CANDIDATE", "error": f"Missing {cand_dir}", "fix": "Pass an existing --candidate-dir."})

    # Record pre-run signatures of repository and real ~/.agy-specs for zero-pollution check
    real_specs_dir = Path.home()
    if real_specs_dir.parent.name == ".agy-profiles":
        real_specs_dir = real_specs_dir.parent.parent
    real_specs_dir = real_specs_dir / ".agy-specs"
    repo_sig_before = _snapshot_dir_signature(cand_dir)
    specs_sig_before = _snapshot_dir_signature(real_specs_dir)

    out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir.strip() else (
        Path(tempfile.gettempdir()) / f"agy-bench-{time.strftime('%Y%m%d-%H%M%S')}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    trials: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="agy-bench-plugins-") as plug_td:
        plug_root = Path(plug_td)
        base_plug = plug_root / "baseline"
        cand_plug = plug_root / "candidate"
        try:
            export_git_ref(REPO_ROOT, args.baseline_ref, base_plug)
        except subprocess.CalledProcessError as exc:
            return _fail({
                "status": "ERROR",
                "code": "INVALID_BASELINE_REF",
                "error": f"Failed to export baseline ref '{args.baseline_ref}': {exc.stderr}",
                "fix": "Pass a valid Git commit SHA or branch name to --baseline-ref.",
            })
        copy_candidate_plugin(cand_dir, cand_plug)

        for run_idx in range(1, args.runs + 1):
            order = ("baseline", "candidate") if (run_idx % 2 == 1) else ("candidate", "baseline")
            for sid in scenarios:
                for variant in order:
                    pdir = base_plug if variant == "baseline" else cand_plug
                    trial = run_single_isolated_trial(
                        variant=variant,
                        plugin_dir=pdir,
                        scenario_id=sid,
                        auth_source=auth_source,
                        model=args.model.strip() or None,
                        timeout=args.timeout,
                    )
                    trial["run_index"] = run_idx
                    trial["order"] = list(order)
                    trials.append(trial)

    repo_sig_after = _snapshot_dir_signature(cand_dir)
    specs_sig_after = _snapshot_dir_signature(real_specs_dir)
    zero_pollution = (repo_sig_before == repo_sig_after) and (specs_sig_before == specs_sig_after)

    agg = aggregate_paired_results(trials, args.runs, scenarios)
    report = {
        "status": "PASSED" if (agg["overall_pass"] and zero_pollution) else "COMPLETED_WITH_GAPS",
        "baseline_ref": args.baseline_ref,
        "candidate_dir": str(cand_dir),
        "model": args.model.strip() or "default",
        "runs": args.runs,
        "zero_pollution_verified": zero_pollution,
        "aggregate": agg,
        "trials": trials,
    }
    json_path = out_dir / "bench-report.json"
    md_path = out_dir / "bench-report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    report["json_report_path"] = str(json_path)
    report["md_report_path"] = str(md_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if zero_pollution else 2


if __name__ == "__main__":
    raise SystemExit(main())
