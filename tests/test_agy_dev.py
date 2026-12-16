#!/usr/bin/env python3
"""Unit tests for agy-dev scripts and plugin validation."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTRACT_SCRIPT = REPO_ROOT / "skills" / "swarm-retro" / "scripts" / "extract_friction.py"
SCAN_SCRIPT = REPO_ROOT / "skills" / "swarm-migrate" / "scripts" / "scan_devloop.py"
PREFLIGHT_SHIP_SCRIPT = REPO_ROOT / "skills" / "swarm-ship" / "scripts" / "preflight_ship.py"
VERIFY_SOP_SCRIPT = REPO_ROOT / "skills" / "create-verification" / "scripts" / "verify_sop.py"
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "validate_plugin.py"


def _run_py(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _write_transcript(brain_root: Path, conv_id: str, entries: list[dict]) -> None:
    log_dir = brain_root / conv_id / ".system_generated" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(item, ensure_ascii=False) for item in entries) + "\n"
    (log_dir / "transcript.jsonl").write_text(body, encoding="utf-8")


class ExtractFrictionTests(unittest.TestCase):
    def test_discovers_swarm_and_subagent_children_without_self_duplication(self) -> None:
        main_id = "11111111-1111-4111-8111-111111111111"
        swarm_child = "22222222-2222-4222-8222-222222222222"
        subagent_child = "33333333-3333-4333-8333-333333333333"
        noise_uuid = "44444444-4444-4444-8444-444444444444"

        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {"step_index": 1, "type": "GENERIC", "content": f"self ref {main_id} random {noise_uuid}"},
                {"step_index": 2, "type": "COMMAND", "content": f"worker {swarm_child} Command exited with code 2"},
                {"step_index": 3, "type": "GENERIC", "content": f"subagent {subagent_child}"},
                {"step_index": 4, "type": "GENERIC", "content": "python extract_friction.py P1 noise"},
                {"step_index": 5, "type": "GENERIC", "content": '{"child_ids": ["fake"]} FAIL noise'},
            ])
            _write_transcript(brain, swarm_child, [
                {"step_index": 1, "type": "TOOL", "error": "port locked", "content": "bind error"},
                {"step_index": 2, "type": "COMMAND", "exit_code": 1, "content": "pytest failed"},
            ])
            _write_transcript(brain, subagent_child, [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "打回 P1-1: missing validation"},
            ])

            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["child_ids"], sorted([swarm_child, subagent_child]))
            self.assertEqual(data["event_count"], 4)
            kinds = {(ev["conv_id"], ev["kind"]) for ev in data["events"]}
            self.assertEqual(kinds, {
                (main_id, "nonzero_exit"),
                (swarm_child, "tool_error"),
                (swarm_child, "nonzero_exit"),
                (subagent_child, "review_or_rework_signal"),
            })

    def test_filters_read_file_and_negated_noise_while_catching_batch_failures(self) -> None:
        main_id = "55555555-5555-4555-8555-555555555555"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {
                    "step_index": 1,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nCompleted At: 2026-12-15\nShowing lines 1-40 of 40\n1: 阻断 FAIL P1 BLOCKED",
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nPartial read (lines 1-20 of 50)\nCommand exited with code 2",
                },
                {
                    "step_index": 3,
                    "type": "PLANNER_RESPONSE",
                    "content": "独立盲审通过，零阻断问题，预检无阻断项，blockers 为空。",
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nChecks: 9/10 passed, 1 failed (wall: 500ms)",
                },
                {
                    "step_index": 5,
                    "type": "GENERIC",
                    "content": "Checks: 1/2 passed, 1 failed\n## [FAIL (exit 2)] smoke_scan_devloop",
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\n## Query 1 [glob] skills/*/SKILL.md\n1: 熔断 FAIL BLOCKED",
                },
                {
                    "step_index": 7,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nChecks: 11/11 passed (wall: 900ms)\n## [PASS] test_blocked_case\nBLOCKED",
                },
                {
                    "step_index": 8,
                    "type": "PLANNER_RESPONSE",
                    "content": "设计原则：三次失败熔断与分流门槛；审查结论 **阻断项（P1）**：无，PASS（无阻断项）。",
                },
                {
                    "step_index": 9,
                    "type": "PLANNER_RESPONSE",
                    "content": "连续两轮同错，已熔断交人工裁决。",
                },
            ])
            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["event_count"], 3, data)
            by_step = {ev["step"]: (ev["kind"], ev["exit_code"]) for ev in data["events"]}
            self.assertEqual(by_step, {
                4: ("batch_check_failed", None),
                5: ("nonzero_exit", 2),
                9: ("review_or_rework_signal", None),
            })

    def test_discovers_multi_profile_brain_root_automatically(self) -> None:
        conv_id = "66666666-6666-4666-8666-666666666666"
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            prof_brain = fake_home / ".agy-profiles" / "2" / ".gemini" / "antigravity-cli" / "brain"
            _write_transcript(prof_brain, conv_id, [
                {"step_index": 1, "type": "COMMAND", "exit_code": 2, "content": "gate failed"},
            ])
            env = {**os.environ, "HOME": str(fake_home)}
            env.pop("ANTIGRAVITY_BRAIN_ROOT", None)
            proc = subprocess.run(
                [sys.executable, str(EXTRACT_SCRIPT), "--conversation-id", conv_id],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(Path(data["brain_root"]), prof_brain)
            self.assertEqual(data["event_count"], 1)

    def test_filters_benign_edit_diffs_and_background_running_handoff(self) -> None:
        main_id = "77777777-7777-4777-8777-777777777777"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {
                    "step_index": 1,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nApplied edits to 1 file(s):\n- skills/swarm-run/SKILL.md: updated\n+ 命中阻断 P1 熔断",
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": "Made 1 replacement in /repo/test.py starting at line 10 (+2/-0 lines).\nBLOCKED FAIL",
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "status": "RUNNING",
                    "content": "Created At: 2026-12-15\nTool is running as a background task with task id: abc/task-1\nTask Description: git push && gh pr create",
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-15\nApplied edits to 1 file(s):\nVerify failed (exit 2)\nCommand exited with code 2",
                },
                {
                    "step_index": 5,
                    "type": "GENERIC",
                    "status": "FAILED",
                    "content": "Tool execution failed unexpectedly",
                },
            ])
            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            by_step = {ev["step"]: (ev["kind"], ev["exit_code"]) for ev in data["events"]}
            self.assertEqual(by_step, {
                4: ("nonzero_exit", 2),
                5: ("status_failed", None),
            })

    def test_excludes_benign_running_and_preserves_main_hard_errors_under_child_overflow(self) -> None:
        main_id = "88888888-8888-4888-8888-888888888888"
        children = [f"99999999-9999-4999-8999-99999999990{i}" for i in range(1, 7)]
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {"step_index": 1, "type": "GENERIC", "content": "workers: " + " ".join(children)},
                {"step_index": 2, "type": "COMMAND", "exit_code": 124, "content": "command timed out"},
                {"step_index": 3, "type": "TOOL", "error": "EADDRINUSE port collision", "content": "bind failed"},
                {"step_index": 4, "type": "COMMAND", "exit_code": 128, "content": "git worktree checkout failed"},
                {"step_index": 5, "type": "GENERIC", "content": "Checks: 1/2 passed, 1 failed\n## [FAIL (exit 1)] pnpm check"},
                {"step_index": 6, "type": "GENERIC", "status": "RUNNING", "content": "async build still running"},
            ])
            for idx, cid in enumerate(children, 1):
                rows = [
                    {"step_index": 1, "type": "GENERIC", "status": "RUNNING", "content": f"worker {idx} running"},
                    {"step_index": 2, "type": "GENERIC", "status": "RUNNING", "content": f"worker {idx} polling"},
                ]
                if idx == 1:
                    rows.append({"step_index": 3, "type": "COMMAND", "exit_code": 1, "content": "worker 1 test failed"})
                for step in range(4, 14):
                    rows.append({
                        "step_index": step,
                        "type": "PLANNER_RESPONSE",
                        "content": f"worker {idx} step {step}: discussing FAIL retry strategy",
                    })
                _write_transcript(brain, cid, rows)

            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain), "--limit", "20")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            events = data["events"]
            self.assertEqual(len(events), 20, data)
            self.assertFalse(any(ev["kind"] == "status_running" for ev in events), events)
            main_steps = {ev["step"] for ev in events if ev["conv_id"] == main_id}
            self.assertEqual(main_steps, {2, 3, 4, 5}, events)
            self.assertTrue(
                any(ev["conv_id"] == children[0] and ev["kind"] == "nonzero_exit" for ev in events),
                events,
            )
            soft_by_child = {
                cid: sum(1 for ev in events if ev["conv_id"] == cid and ev["kind"] == "review_or_rework_signal")
                for cid in children
            }
            self.assertTrue(all(count >= 2 for count in soft_by_child.values()), soft_by_child)

    def test_prioritizes_hard_errors_over_soft_signals_and_fair_quota_when_hard_overflows(self) -> None:
        single_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            rows = [
                {"step_index": 1, "type": "TOOL", "error": "boom 1", "content": "early tool error"},
                {"step_index": 2, "type": "COMMAND", "exit_code": 2, "content": "early exit error"},
            ] + [
                {"step_index": s, "type": "PLANNER_RESPONSE", "content": f"step {s} REWORK note"}
                for s in range(3, 25)
            ]
            _write_transcript(brain, single_id, rows)
            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", single_id, "--brain-root", str(brain), "--limit", "5")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            steps = [ev["step"] for ev in json.loads(proc.stdout)["events"]]
            self.assertEqual(steps, [1, 2, 22, 23, 24])

        main_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        children = [f"cccccccc-cccc-4ccc-8ccc-ccccccccccc{i}" for i in range(1, 5)]
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            main_rows = [{"step_index": 1, "type": "GENERIC", "content": " ".join(children)}] + [
                {"step_index": s, "type": "COMMAND", "exit_code": 1, "content": f"main fail {s}"}
                for s in range(2, 12)
            ]
            _write_transcript(brain, main_id, main_rows)
            for idx, cid in enumerate(children, 1):
                _write_transcript(brain, cid, [
                    {"step_index": s, "type": "COMMAND", "exit_code": 1, "content": f"child {idx} fail {s}"}
                    for s in range(1, 9)
                ])
            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain), "--limit", "10")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            events = json.loads(proc.stdout)["events"]
            self.assertEqual(len(events), 10)
            main_kept = [ev for ev in events if ev["conv_id"] == main_id]
            self.assertEqual(len(main_kept), 5)
            for cid in children:
                self.assertGreaterEqual(sum(1 for ev in events if ev["conv_id"] == cid), 1)

    def test_captures_system_message_and_send_message_rejects_while_ignoring_pass_rechecks(self) -> None:
        main_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        reviewer_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {
                    "step_index": 1,
                    "type": "SYSTEM_MESSAGE",
                    "content": "System guidance without agent message header: FAIL BLOCKED P1",
                },
                {
                    "step_index": 2,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-16T02:53:37Z sender={reviewer_id} "
                        "priority=MESSAGE_PRIORITY_HIGH content=### 审查结论\n**REJECT**\n\n### 阻断项（P1）\n"
                        "1. **P1-1：遗漏已定决策**\n</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 3,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{
                        "name": "send_message",
                        "args": {
                            "Recipient": f'"{reviewer_id}"',
                            "Message": '"已针对全部 3 项 P1 完成修复，请核验后返回最终 `PASS` 或 `REJECT` 结论。"',
                        },
                    }],
                },
                {
                    "step_index": 4,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-16T02:57:00Z sender={reviewer_id} "
                        "priority=MESSAGE_PRIORITY_HIGH content=### 审查结论\n**PASS**（全部 3 项 P1 均已准确落盘）\n\n"
                        "### 阻断项（P1）\n无\n- **P1-1 已关闭**\n</SYSTEM_MESSAGE>"
                    ),
                },
            ])
            _write_transcript(brain, reviewer_id, [
                {
                    "step_index": 10,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{
                        "name": "send_message",
                        "args": {
                            "Recipient": f'"{main_id}"',
                            "Message": '"### 审查结论\\n**REJECT**\\n1. **P1-1：缺少约束**"',
                        },
                    }],
                },
                {
                    "step_index": 20,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{
                        "name": "send_message",
                        "args": {
                            "Recipient": f'"{main_id}"',
                            "Message": '"### 审查结论\\n**PASS**\\n### 阻断项（P1）\\n无\\n- **P1-1 已关闭**"',
                        },
                    }],
                },
            ])
            proc = _run_py(EXTRACT_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["child_ids"], [reviewer_id])
            got = [(ev["conv_id"], ev["step"], ev["kind"]) for ev in data["events"]]
            self.assertEqual(got, [
                (main_id, 2, "review_or_rework_signal"),
                (reviewer_id, 10, "review_or_rework_signal"),
            ])
            self.assertTrue(data["events"][0]["snippet"].startswith("### 审查结论 **REJECT**"))
            self.assertTrue(data["events"][1]["snippet"].startswith("### 审查结论 **REJECT**"))


class ScanDevloopTests(unittest.TestCase):
    def _init_git(self, repo: Path) -> None:
        subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@users.noreply.github.com"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)

    def _commit_all(self, repo: Path, msg: str) -> None:
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=str(repo), check=True, capture_output=True)

    def test_dirty_worktree_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "README.md").write_text("# hi\n", encoding="utf-8")
            self._commit_all(repo, "init")
            (repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
            proc = _run_py(SCAN_SCRIPT, "--cwd", str(repo))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "DIRTY_WORKTREE")
            self.assertTrue(data["fix"])

    def test_malformed_agents_markers_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text("<!-- devloop:index:start -->\nonly start\n", encoding="utf-8")
            proc = _run_py(SCAN_SCRIPT, "--cwd", str(repo))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "MALFORMED_AGENTS_MARKERS")

    def test_scans_legacy_assets_invariants_and_dangling_refs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "AGENTS.md").write_text(
                "<!-- devloop:index:start -->\n## DevLoop\n/hakimi\n<!-- devloop:index:end -->\n",
                encoding="utf-8",
            )
            (repo / ".gitignore").write_text("/.loop/reviews/\n.agents/\n", encoding="utf-8")
            (repo / ".loop").mkdir()
            (repo / ".loop" / "config.json").write_text(json.dumps({"mode": "external"}), encoding="utf-8")
            (repo / ".loop" / "DESIGN.md").write_text("# Design\n", encoding="utf-8")
            (repo / "DECISIONS.md").write_text(
                "2026-12-01 | [active] | use stdlib | drop deps | need async\n"
                "2026-11-01 | [superseded by 2026-12-01] | old choice | none | none\n",
                encoding="utf-8",
            )
            (repo / "FEATURE_MAP.md").write_text(
                "| 版本 | 功能 | 入口 | 验证 |\n| v0.1 | x | cli | python .opencode/skills/loop-review/scripts/arch_gate.py --json . |\n\n## 不变量\n\n- invariant 1\n",
                encoding="utf-8",
            )
            self._commit_all(repo, "legacy")

            proc = _run_py(SCAN_SCRIPT, "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "READY")
            self.assertEqual(data["agents_md"]["action"], "delete_file")
            self.assertEqual(data["dot_loop"]["preserved_docs"], ["DESIGN.md"])
            self.assertEqual(data["dot_loop"]["mode"], "external")
            self.assertTrue(data["gitignore"]["ignores_agents"])
            self.assertEqual(len(data["gitignore"]["loop_entries"]), 1)
            self.assertEqual(data["decisions"]["active_count"], 1)
            self.assertEqual(data["decisions"]["superseded_count"], 1)
            self.assertTrue(data["feature_map"]["has_invariants"])
            matches = {item["match"] for item in data["dangling_refs"]}
            self.assertIn(".opencode/skills/", matches)
            self.assertIn("/hakimi", matches)

    def test_custom_agents_md_strips_only_marker_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Keep Me\n\n<!-- devloop:index:start -->\nold\n<!-- devloop:index:end -->\n",
                encoding="utf-8",
            )
            proc = _run_py(SCAN_SCRIPT, "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0)
            data = json.loads(proc.stdout)
            self.assertEqual(data["agents_md"]["action"], "strip_markers_only")


class PreflightShipTests(unittest.TestCase):
    def _init_repo_on_main(self, repo: Path) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@users.noreply.github.com"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)
        (repo / "plugin.json").write_text(json.dumps({"name": "demo", "version": "0.3.0"}), encoding="utf-8")
        self._commit_all(repo, "init")

    def _commit_all(self, repo: Path, msg: str) -> None:
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=str(repo), check=True, capture_output=True)

    def test_dirty_worktree_and_pr_on_base_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_repo_on_main(repo)
            (repo / "dirty.txt").write_text("x\n", encoding="utf-8")
            proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "pr")
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            codes = {b["code"] for b in data["blockers"]}
            self.assertIn("DIRTY_WORKTREE", codes)
            self.assertIn("ON_BASE_BRANCH", codes)

    def test_feature_branch_ready_merge_release_and_tag_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_repo_on_main(repo)
            subprocess.run(["git", "checkout", "-b", "feat/demo"], cwd=str(repo), check=True, capture_output=True)
            (repo / "a.txt").write_text("one\n", encoding="utf-8")
            self._commit_all(repo, "feat: add a")
            (repo / "b.txt").write_text("two\n", encoding="utf-8")
            self._commit_all(repo, "feat: add b")

            proc_merge = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_merge.returncode, 0, proc_merge.stdout + proc_merge.stderr)
            merge_data = json.loads(proc_merge.stdout)
            self.assertEqual(merge_data["status"], "READY")
            self.assertEqual(merge_data["recommended_strategy"], "squash")
            self.assertEqual(merge_data["commits_ahead"], 2)
            self.assertEqual(merge_data["version_files"], [{"path": "plugin.json", "version": "0.3.0"}])

            proc_rel = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "release", "--tag", "v0.4.0")
            self.assertEqual(proc_rel.returncode, 0, proc_rel.stdout + proc_rel.stderr)

            subprocess.run(["git", "tag", "-a", "v0.4.0", "-m", "v0.4.0"], cwd=str(repo), check=True, capture_output=True)
            proc_dup = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "release", "--tag", "v0.4.0")
            self.assertEqual(proc_dup.returncode, 2)
            codes = {b["code"] for b in json.loads(proc_dup.stdout)["blockers"]}
            self.assertIn("TAG_ALREADY_EXISTS", codes)

    def test_base_diverged_and_secret_in_diff_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_repo_on_main(repo)
            subprocess.run(["git", "checkout", "-b", "feat/secret"], cwd=str(repo), check=True, capture_output=True)
            leaked = "ghp" + "_1234567890abcdef"
            (repo / "leak.txt").write_text(f"token={leaked}\n", encoding="utf-8")
            self._commit_all(repo, "feat: leak")
            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            (repo / "main_only.txt").write_text("ahead\n", encoding="utf-8")
            self._commit_all(repo, "chore: main ahead")
            subprocess.run(["git", "checkout", "feat/secret"], cwd=str(repo), check=True, capture_output=True)

            proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc.returncode, 2)
            codes = {b["code"] for b in json.loads(proc.stdout)["blockers"]}
            self.assertIn("BASE_DIVERGED", codes)
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)

    def test_pr_blocks_local_base_ahead_of_remote_and_remote_diverged(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            origin = root / "origin.git"
            repo = root / "repo"
            other = root / "other"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
            repo.mkdir()
            self._init_repo_on_main(repo)
            subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(repo), check=True, capture_output=True)

            # Add an unpushed commit on local main (with a secret too) and branch from local main
            leaked = "ghp" + "_unpushedlocalbase1234"
            (repo / "local_main_only.txt").write_text(f"token={leaked}\n", encoding="utf-8")
            self._commit_all(repo, "chore: unpushed local main commit")
            subprocess.run(["git", "checkout", "-b", "feat/pr-scope"], cwd=str(repo), check=True, capture_output=True)
            (repo / "feature.txt").write_text("clean feature\n", encoding="utf-8")
            self._commit_all(repo, "feat: add feature")

            proc_pr = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "pr")
            self.assertEqual(proc_pr.returncode, 2, proc_pr.stdout + proc_pr.stderr)
            pr_data = json.loads(proc_pr.stdout)
            codes = {b["code"] for b in pr_data["blockers"]}
            self.assertIn("LOCAL_BASE_AHEAD_OF_REMOTE", codes)
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)
            self.assertEqual(pr_data["commits_ahead"], 1)
            self.assertEqual(pr_data["remote_commits_ahead"], 2)
            self.assertEqual(len(pr_data["remote_changed_files"]), 2)
            for blocker in pr_data["blockers"]:
                self.assertTrue(blocker.get("fix"))

            # Local merge mode should NOT block on LOCAL_BASE_AHEAD_OF_REMOTE
            proc_merge = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_merge.returncode, 0, proc_merge.stdout + proc_merge.stderr)

            # Reset local main to origin/main, advance origin/main from another clone, then fetch
            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "checkout", "-b", "feat/stale-remote"], cwd=str(repo), check=True, capture_output=True)
            (repo / "stale.txt").write_text("ok\n", encoding="utf-8")
            self._commit_all(repo, "feat: before remote advance")

            subprocess.run(["git", "clone", str(origin), str(other)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@users.noreply.github.com"], cwd=str(other), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(other), check=True, capture_output=True)
            (other / "upstream.txt").write_text("new on remote\n", encoding="utf-8")
            self._commit_all(other, "chore: remote main advance")
            subprocess.run(["git", "push", "origin", "main"], cwd=str(other), check=True, capture_output=True)

            subprocess.run(["git", "fetch", "origin"], cwd=str(repo), check=True, capture_output=True)
            proc_div = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "pr")
            self.assertEqual(proc_div.returncode, 2, proc_div.stdout + proc_div.stderr)
            div_codes = {b["code"] for b in json.loads(proc_div.stdout)["blockers"]}
            self.assertIn("REMOTE_BASE_DIVERGED", div_codes)

    def test_detects_base_branch_occupied_by_sibling_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main_wt = root / "repo-main"
            feat_wt = root / "repo-feat"
            main_wt.mkdir()
            self._init_repo_on_main(main_wt)
            subprocess.run(
                ["git", "worktree", "add", "-b", "feat/wt-test", str(feat_wt)],
                cwd=str(main_wt),
                check=True,
                capture_output=True,
            )
            (feat_wt / "feature.txt").write_text("hello\n", encoding="utf-8")
            self._commit_all(feat_wt, "feat: add worktree feature")

            # Clean sibling main worktree: merge/release READY with warning; pr READY without merge/tag warning
            for mode in ("merge", "release"):
                extra = ["--tag", "v0.4.0"] if mode == "release" else []
                proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(feat_wt), "--mode", mode, "--base", "main", *extra)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["status"], "READY")
                self.assertEqual(Path(data["base_branch_worktree"]).resolve(), main_wt.resolve())
                self.assertTrue(
                    any(str(main_wt.resolve()) in w and "git checkout main" in w for w in data["warnings"]),
                    data["warnings"],
                )

            proc_pr_clean = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(feat_wt), "--mode", "pr", "--base", "main")
            self.assertEqual(proc_pr_clean.returncode, 0, proc_pr_clean.stdout + proc_pr_clean.stderr)
            pr_clean_data = json.loads(proc_pr_clean.stdout)
            self.assertEqual(Path(pr_clean_data["base_branch_worktree"]).resolve(), main_wt.resolve())
            self.assertFalse(any("git checkout main" in w for w in pr_clean_data["warnings"]), pr_clean_data["warnings"])

            # Dirty sibling main worktree: merge/release BLOCKED with BASE_WORKTREE_DIRTY; pr still READY
            (main_wt / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")
            for mode in ("merge", "release"):
                extra = ["--tag", "v0.4.0"] if mode == "release" else []
                proc_dirty = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(feat_wt), "--mode", mode, "--base", "main", *extra)
                self.assertEqual(proc_dirty.returncode, 2, proc_dirty.stdout + proc_dirty.stderr)
                dirty_data = json.loads(proc_dirty.stdout)
                self.assertEqual(dirty_data["status"], "BLOCKED")
                self.assertEqual(Path(dirty_data["base_branch_worktree"]).resolve(), main_wt.resolve())
                dirty_blockers = [b for b in dirty_data["blockers"] if b["code"] == "BASE_WORKTREE_DIRTY"]
                self.assertEqual(len(dirty_blockers), 1, dirty_data["blockers"])
                self.assertTrue(dirty_blockers[0].get("fix"))

            proc_pr_dirty = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(feat_wt), "--mode", "pr", "--base", "main")
            self.assertEqual(proc_pr_dirty.returncode, 0, proc_pr_dirty.stdout + proc_pr_dirty.stderr)
            pr_dirty_data = json.loads(proc_pr_dirty.stdout)
            self.assertEqual(pr_dirty_data["status"], "READY")
            self.assertEqual(Path(pr_dirty_data["base_branch_worktree"]).resolve(), main_wt.resolve())

            # When already on base branch, base_branch_worktree is empty
            (main_wt / "uncommitted.txt").unlink()
            proc_on_base = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(main_wt), "--mode", "release", "--base", "main", "--tag", "v0.4.0")
            self.assertEqual(proc_on_base.returncode, 0, proc_on_base.stdout + proc_on_base.stderr)
            self.assertEqual(json.loads(proc_on_base.stdout)["base_branch_worktree"], "")

            # Missing/prunable sibling base worktree: merge/release BLOCKED with BASE_WORKTREE_MISSING; pr still READY
            main_wt2 = root / "repo-main-2"
            feat_wt2 = root / "repo-feat-2"
            main_wt2.mkdir()
            self._init_repo_on_main(main_wt2)
            subprocess.run(["git", "checkout", "-b", "feat/missing-wt"], cwd=str(main_wt2), check=True, capture_output=True)
            (main_wt2 / "x.txt").write_text("x\n", encoding="utf-8")
            self._commit_all(main_wt2, "feat: add x")
            subprocess.run(["git", "worktree", "add", str(feat_wt2), "main"], cwd=str(main_wt2), check=True, capture_output=True)
            shutil.rmtree(feat_wt2)
            proc_missing = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(main_wt2), "--mode", "merge", "--base", "main")
            self.assertEqual(proc_missing.returncode, 2, proc_missing.stdout + proc_missing.stderr)
            missing_data = json.loads(proc_missing.stdout)
            missing_blockers = [b for b in missing_data["blockers"] if b["code"] == "BASE_WORKTREE_MISSING"]
            self.assertEqual(len(missing_blockers), 1, missing_data["blockers"])
            self.assertTrue(missing_blockers[0].get("fix"))
            proc_missing_pr = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(main_wt2), "--mode", "pr", "--base", "main")
            self.assertEqual(proc_missing_pr.returncode, 0, proc_missing_pr.stdout + proc_missing_pr.stderr)

    def test_detects_nested_subpackage_version_files_and_skips_ignored_or_versionless(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            outside = root / "outside"
            repo.mkdir()
            outside.mkdir()
            (outside / "package.json").write_text(json.dumps({"version": "8.8.8"}), encoding="utf-8")
            self._init_repo_on_main(repo)
            (repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "0.6.0"\n', encoding="utf-8")
            (repo / "frontend").mkdir()
            (repo / "frontend" / "package.json").write_text(
                json.dumps({"name": "demo-web", "version": "0.6.0"}), encoding="utf-8"
            )
            (repo / "ui").mkdir()
            (repo / "ui" / "package.json").write_text(
                json.dumps({"name": "demo-ui", "version": "0.6.0"}), encoding="utf-8"
            )
            (repo / "backend").mkdir()
            (repo / "backend" / "pyproject.toml").write_text(
                '[tool.commitizen]\nversion = "9.9.9"\n\n[project]\nname = "demo-api"\nversion = "0.6.0"\n',
                encoding="utf-8",
            )
            (repo / "poetry_app").mkdir()
            (repo / "poetry_app" / "pyproject.toml").write_text(
                '[tool.poetry]\nname = "demo-poetry"\nversion = "0.6.0"\n',
                encoding="utf-8",
            )
            (repo / "rust_pkg").mkdir()
            (repo / "rust_pkg" / "Cargo.toml").write_text(
                '[dependencies.serde]\nversion = "1.0.200"\n\n[package]\nname = "demo-rs"\nversion = "0.6.0"\n',
                encoding="utf-8",
            )
            (repo / "rust_ws").mkdir()
            (repo / "rust_ws" / "Cargo.toml").write_text(
                '[workspace.package]\nversion = "0.6.0"\n\n[[bin]]\nname = "cli"\nversion = "9.9.9"\n',
                encoding="utf-8",
            )
            # Should be skipped: ignored dirs, hidden dirs, nested depth > 1, non-package TOML sections,
            # non-string JSON version, versionless manifest, symlinked subdirs and symlinked manifests
            (repo / "node_modules" / "pkg").mkdir(parents=True)
            (repo / "node_modules" / "package.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")
            (repo / "tests").mkdir()
            (repo / "tests" / "package.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")
            (repo / ".hidden").mkdir()
            (repo / ".hidden" / "package.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")
            (repo / "scripts").mkdir()
            (repo / "scripts" / "package.json").write_text(json.dumps({"private": True}), encoding="utf-8")
            (repo / "bool_ver").mkdir()
            (repo / "bool_ver" / "package.json").write_text(json.dumps({"version": True}), encoding="utf-8")
            (repo / "tool_only").mkdir()
            (repo / "tool_only" / "pyproject.toml").write_text(
                '[tool.some_tool]\nversion = "2.0"\n', encoding="utf-8"
            )
            (repo / "deps_only").mkdir()
            (repo / "deps_only" / "Cargo.toml").write_text(
                '[dependencies.serde]\nversion = "1.0.200"\n', encoding="utf-8"
            )
            (repo / "frontend" / "deep").mkdir()
            (repo / "frontend" / "deep" / "package.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")
            (repo / "linked_dir").symlink_to(outside, target_is_directory=True)
            (repo / "real_dir").mkdir()
            (repo / "real_dir" / "package.json").symlink_to(outside / "package.json")
            self._commit_all(repo, "chore: add manifests")

            subprocess.run(["git", "checkout", "-b", "feat/ver"], cwd=str(repo), check=True, capture_output=True)
            (repo / "change.txt").write_text("ok\n", encoding="utf-8")
            self._commit_all(repo, "feat: bump test")

            proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "release", "--tag", "v0.7.0")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            vfiles = json.loads(proc.stdout)["version_files"]
            self.assertEqual(
                vfiles,
                [
                    {"path": "plugin.json", "version": "0.3.0"},
                    {"path": "pyproject.toml", "version": "0.6.0"},
                    {"path": "backend/pyproject.toml", "version": "0.6.0"},
                    {"path": "frontend/package.json", "version": "0.6.0"},
                    {"path": "poetry_app/pyproject.toml", "version": "0.6.0"},
                    {"path": "rust_pkg/Cargo.toml", "version": "0.6.0"},
                    {"path": "rust_ws/Cargo.toml", "version": "0.6.0"},
                    {"path": "ui/package.json", "version": "0.6.0"},
                ],
            )


class VerifySopTests(unittest.TestCase):
    def _init_git(self, repo: Path) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@users.noreply.github.com"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)

    def _commit_all(self, repo: Path, msg: str) -> None:
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=str(repo), check=True, capture_output=True)

    def test_probe_create_mode_detects_surfaces_norms_and_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "package.json").write_text(
                json.dumps({
                    "name": "demo-web",
                    "dependencies": {"react": "^19.0.0"},
                    "scripts": {"dev": "vite", "build": "vite build", "test": "vitest run"},
                }),
                encoding="utf-8",
            )
            (repo / "DESIGN.md").write_text("# Design\n", encoding="utf-8")
            self._commit_all(repo, "init")

            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "READY")
            self.assertEqual(data["mode"], "create")
            self.assertIn("web", data["surfaces"])
            self.assertIn("DESIGN.md", data["existing_norms"])
            cmd_names = {item["name"] for item in data["candidate_commands"]}
            self.assertTrue({"dev", "build", "test"}.issubset(cmd_names))
            self.assertFalse(data["git"]["dirty"])
            self.assertFalse(data["git"]["suspected_external"])

    def test_probe_refresh_mode_dirty_and_external_remote(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "VERIFICATION.md").write_text("# V\n\n## 1. 启动与环境准备\n", encoding="utf-8")
            self._commit_all(repo, "init")
            subprocess.run(
                ["git", "remote", "add", "upstream", "https://example.com/upstream/repo.git"],
                cwd=str(repo),
                check=True,
                capture_output=True,
            )
            (repo / "wip.txt").write_text("dirty\n", encoding="utf-8")
            exclude_file = repo / ".git" / "info" / "exclude"
            exclude_file.write_text("VERIFICATION.md\n", encoding="utf-8")

            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["mode"], "refresh")
            self.assertTrue(data["git"]["dirty"])
            self.assertTrue(data["git"]["suspected_external"])
            self.assertTrue(data["verification_doc"]["exists"])
            self.assertTrue(data["verification_doc"]["excluded_in_git_info"])
            self.assertEqual(data["verification_doc"]["headings"], ["1. 启动与环境准备"])

    def test_probe_invalid_directory_exits_two(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(missing))
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["status"], "INVALID_CWD")

    def test_check_passes_valid_verification_doc(self) -> None:
        valid_doc = (
            "# VERIFICATION.md\n\n"
            "## 1. 启动与环境准备\n- Python 3.12\n\n"
            "## 2. 快速机械门禁\n- `python -m unittest`\n\n"
            "## 3. 核心业务冒烟与交互路径\n- 运行 CLI 主入口确认返回 0。\n\n"
            "## 4. 项目专属高风险不变量\n- 重复提交订单不得扣减两次库存。\n\n"
            "## 5. 明确豁免项\n- 第三方支付回调仅做人工抽检。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASSED")
            self.assertEqual(data["issues"], [])

    def test_check_blocks_missing_sections_placeholders_secrets_and_bom(self) -> None:
        leaked = "ghp" + "_1234567890abcdef"
        fake_home = "/Users" + "/alice/project"
        bad_doc = (
            "# VERIFICATION.md\n\n"
            "## 1. 启动与环境准备\n"
            "- TODO fill startup command\n"
            f"- token={leaked}\n"
            f"- local={fake_home}\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_bytes(b"\xef\xbb\xbf" + bad_doc.encode("utf-8"))
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "FAILED")
            codes = {item["code"] for item in data["issues"]}
            self.assertIn("UTF8_BOM", codes)
            self.assertIn("MISSING_SECTION", codes)
            self.assertIn("PLACEHOLDER_REMAINING", codes)
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)

    def test_check_passes_minimal_three_core_sections(self) -> None:
        minimal_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n\n"
            "```bash\n"
            "python3 -m unittest discover -s tests -v\n"
            "```\n\n"
            "## 核心业务冒烟与交互路径\n"
            "- 运行 `python3 cli.py --help` 确认返回 0。\n\n"
            "## 项目专属高风险不变量\n"
            "- 幂等重试不得重复扣款。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(minimal_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASSED")
            self.assertEqual(data["issues"], [])

    def test_check_blocks_empty_or_comment_only_gate_code_block(self) -> None:
        base_tail = (
            "\n## 核心业务冒烟与交互路径\n- 执行冒烟命令。\n\n"
            "## 项目专属高风险不变量\n- 状态不可回退。\n"
        )
        cases = [
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n```\n" + base_tail,
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n# run tests here\n// second comment\n```\n" + base_tail,
        ]
        for content in cases:
            with tempfile.TemporaryDirectory() as td:
                doc = Path(td) / "VERIFICATION.md"
                doc.write_text(content, encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
                self.assertEqual(proc.returncode, 2, proc.stdout)
                data = json.loads(proc.stdout)
                codes = {item["code"] for item in data["issues"]}
                self.assertIn("EMPTY_GATE_CODE_BLOCK", codes)
                for item in data["issues"]:
                    self.assertTrue(item.get("fix"))

        valid_with_comment = (
            "# VERIFICATION.md\n\n## 快速机械门禁\n\n```bash\n# local tests\npython3 -m unittest\n```\n"
            + base_tail
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_with_comment, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_check_blocks_root_local_path(self) -> None:
        fake_root = "/root" + "/workspace/secret-project"
        bad_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n- `python3 -m unittest`\n\n"
            f"## 核心业务冒烟与交互路径\n- 位于 `{fake_root}`。\n\n"
            "## 项目专属高风险不变量\n- 保持脱敏。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(bad_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            codes = {item["code"] for item in data["issues"]}
            self.assertIn("SECRET_OR_LOCAL_PATH", codes)

    def test_check_exempts_angle_cli_args_in_code_but_blocks_real_placeholders(self) -> None:
        valid_cli_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n\n"
            "```bash\n"
            "python3 scripts/verify_sop.py check --file <path>\n"
            "python3 tool.py <command>\n"
            "```\n\n"
            "## 核心业务冒烟与交互路径\n"
            "- 运行 `python3 scripts/verify_sop.py check --file <path>` 或 ``cli <command>`` 核对用法。\n\n"
            "## 项目专属高风险不变量\n"
            "- CLI 参数解析不得静默吞错。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(valid_cli_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        prose_angle_doc = (
            "# VERIFICATION.md\n\n"
            "## 快速机械门禁\n- `python3 -m unittest`\n\n"
            "## 核心业务冒烟与交互路径\n- 打开 <path> 并执行 <command>。\n\n"
            "## 项目专属高风险不变量\n- 无异常。\n"
        )
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "VERIFICATION.md"
            doc.write_text(prose_angle_doc, encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
            self.assertEqual(proc.returncode, 2)
            codes = {item["code"] for item in json.loads(proc.stdout)["issues"]}
            self.assertIn("PLACEHOLDER_REMAINING", codes)

        for real_placeholder in ("TODO", "待补充", "替换为本仓库", "<填写路径>", "{{cmd}}"):
            bad_code_doc = (
                "# VERIFICATION.md\n\n"
                "## 快速机械门禁\n\n"
                "```bash\n"
                f"echo {real_placeholder}\n"
                "```\n\n"
                "## 核心业务冒烟与交互路径\n- 执行冒烟。\n\n"
                "## 项目专属高风险不变量\n- 保持稳定。\n"
            )
            with tempfile.TemporaryDirectory() as td:
                doc = Path(td) / "VERIFICATION.md"
                doc.write_text(bad_code_doc, encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "check", "--file", str(doc))
                self.assertEqual(proc.returncode, 2, f"Expected failure for {real_placeholder}: {proc.stdout}")
                codes = {item["code"] for item in json.loads(proc.stdout)["issues"]}
                self.assertIn("PLACEHOLDER_REMAINING", codes)

    def test_probe_detects_js_lockfile_package_managers(self) -> None:
        cases = (
            ("pnpm-lock.yaml", "pnpm"),
            ("yarn.lock", "yarn"),
            ("bun.lock", "bun"),
            ("bun.lockb", "bun"),
            (None, "npm"),
        )
        for lockfile, expected_pm in cases:
            with tempfile.TemporaryDirectory() as td:
                repo = Path(td)
                (repo / "package.json").write_text(
                    json.dumps({"name": "demo", "scripts": {"test": "vitest run", "build": "vite build"}}),
                    encoding="utf-8",
                )
                if lockfile:
                    (repo / lockfile).write_text("", encoding="utf-8")
                proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["tooling"]["js_package_manager"], expected_pm)
                cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
                self.assertEqual(cmds["test"], f"{expected_pm} run test")
                self.assertEqual(cmds["build"], f"{expected_pm} run build")

    def test_probe_detects_python_uv_pytest_ruff_and_interpreters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "pyproject.toml").write_text(
                "[project]\nname = 'demo'\n\n[tool.pytest.ini_options]\ntestpaths = ['tests']\n\n[tool.ruff]\nline-length = 100\n",
                encoding="utf-8",
            )
            (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
            (repo / "tests").mkdir()
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertIn("python", data["surfaces"])
            self.assertTrue(data["tooling"]["uv"])
            self.assertIn(data["tooling"]["preferred_python"], ("python3", "python"))
            self.assertTrue(data["tooling"]["python_interpreters"])
            cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
            self.assertEqual(cmds["pytest"], "uv run pytest")
            self.assertEqual(cmds["ruff"], "uv run ruff check .")

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            proc = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            preferred = data["tooling"]["preferred_python"]
            cmds = {item["name"]: item["command"] for item in data["candidate_commands"]}
            self.assertEqual(cmds["pytest"], f"{preferred} -m pytest")

    def test_probe_suspected_external_conservative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_git(repo)
            (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
            self._commit_all(repo, "init")
            subprocess.run(
                ["git", "remote", "add", "origin", "https://example.com/me/repo.git"],
                cwd=str(repo),
                check=True,
                capture_output=True,
            )
            proc_self = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc_self.returncode, 0, proc_self.stdout + proc_self.stderr)
            self.assertFalse(json.loads(proc_self.stdout)["git"]["suspected_external"])

            exclude_file = repo / ".git" / "info" / "exclude"
            exclude_file.write_text("VERIFICATION.md\n", encoding="utf-8")
            proc_excl = _run_py(VERIFY_SOP_SCRIPT, "probe", "--cwd", str(repo))
            self.assertEqual(proc_excl.returncode, 0, proc_excl.stdout + proc_excl.stderr)
            data_excl = json.loads(proc_excl.stdout)
            self.assertTrue(data_excl["git"]["suspected_external"])
            self.assertTrue(data_excl["verification_doc"]["excluded_in_git_info"])


class ValidatePluginTests(unittest.TestCase):
    def test_validate_plugin_skip_agy_passes(self) -> None:
        proc = _run_py(VALIDATE_SCRIPT, "--root", str(REPO_ROOT), "--skip-agy")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_nine_skills_refs_readme_and_lint_sync(self) -> None:
        skill_names = {p.name for p in (REPO_ROOT / "skills").iterdir() if p.is_dir()}
        self.assertEqual(
            skill_names,
            {
                "create-verification",
                "debug-fix",
                "grilling",
                "skill-authoring",
                "swarm-migrate",
                "swarm-retro",
                "swarm-run",
                "swarm-ship",
                "to-spec",
            },
        )
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| `/agy-dev:grilling` |", readme)
        self.assertIn("| `/agy-dev:create-verification` |", readme)
        self.assertIn("| `/agy-dev:debug-fix` |", readme)
        self.assertIn("| `/agy-dev:swarm-ship` |", readme)
        self.assertIn("| `/agy-dev:skill-authoring` |", readme)
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "grill-modes.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "debug-fix" / "references" / "debug-playbook.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "create-verification" / "assets" / "verification-template.md").is_file())
        self.assertTrue(VERIFY_SOP_SCRIPT.is_file())
        self.assertTrue(PREFLIGHT_SHIP_SCRIPT.is_file())
        root_lint = (REPO_ROOT / "scripts" / "lint_skill.py").read_bytes()
        skill_lint = (REPO_ROOT / "skills" / "skill-authoring" / "scripts" / "lint_skill.py").read_bytes()
        self.assertEqual(root_lint, skill_lint)

    def test_debug_fix_skill_and_swarm_run_review_verification_handoff(self) -> None:
        debug_skill = (REPO_ROOT / "skills" / "debug-fix" / "SKILL.md").read_text(encoding="utf-8")
        to_spec = (REPO_ROOT / "skills" / "to-spec" / "SKILL.md").read_text(encoding="utf-8")
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn("disable-model-invocation: true", debug_skill)
        self.assertIn("references/debug-playbook.md", debug_skill)
        self.assertIn("先报诊单再动手", debug_skill)
        self.assertIn("/agy-dev:grilling", debug_skill)
        self.assertIn("/agy-dev:to-spec", debug_skill)
        self.assertIn("/agy-dev:swarm-run", debug_skill)
        self.assertIn("/agy-dev:create-verification", debug_skill)
        self.assertIn("严禁拿项目 `VERIFICATION.md` 的常规冒烟套路", debug_skill)
        self.assertIn("/agy-dev:debug-fix", to_spec)
        self.assertIn("/agy-dev:debug-fix", swarm_run)

        route_a = swarm_run.split("### 路线 A", 1)[1].split("### 路线 B", 1)[0]
        route_b = swarm_run.split("### 路线 B", 1)[1].split("### 模型、端口与交付规则", 1)[0]
        self.assertIn("VERIFICATION.md", route_a)
        self.assertIn("VERIFICATION.md", route_b)
        self.assertIn("Hydrogen High", swarm_run)
        self.assertIn("继承主会话模型", swarm_run)

    def test_swarm_run_route_b_delivery_closure_and_authoritative_sha(self) -> None:
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        route_b = swarm_run.split("### 路线 B", 1)[1].split("### 模型、端口与交付规则", 1)[0]

        self.assertIn("git rev-parse HEAD", route_b)
        self.assertIn("40 位", route_b)
        self.assertIn("@coordinator [done]", route_b)
        self.assertIn("waiting", route_b)
        self.assertIn("git -C <worker_worktree> rev-parse HEAD", route_b)
        self.assertIn("分支 ref", route_b)

    def test_to_spec_and_swarm_run_verify_paths_and_impacted_tests_before_scope_freeze(self) -> None:
        to_spec = (REPO_ROOT / "skills" / "to-spec" / "SKILL.md").read_text(encoding="utf-8")
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        route_b = swarm_run.split("### 路线 B", 1)[1].split("### 模型、端口与交付规则", 1)[0]

        self.assertIn("只读盘面核查", to_spec)
        self.assertIn("[新建]", to_spec)
        self.assertIn("测试与夹具目录", to_spec)
        self.assertIn("存在性核验", route_b)
        self.assertIn("[新建]", route_b)
        self.assertIn("测试与夹具目录", route_b)

    def test_verification_handoff_in_to_spec_and_swarm_run(self) -> None:
        to_spec = (REPO_ROOT / "skills" / "to-spec" / "SKILL.md").read_text(encoding="utf-8")
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("VERIFICATION.md", to_spec)
        self.assertIn("VERIFICATION.md", swarm_run)

    def test_grilling_feasibility_prototype_and_downstream_handoff(self) -> None:
        grilling_skill = (REPO_ROOT / "skills" / "grilling" / "SKILL.md").read_text(encoding="utf-8")
        eng_lenses = (REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").read_text(encoding="utf-8")
        grill_modes = (REPO_ROOT / "skills" / "grilling" / "references" / "grill-modes.md").read_text(encoding="utf-8")
        to_spec = (REPO_ROOT / "skills" / "to-spec" / "SKILL.md").read_text(encoding="utf-8")
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn("可行性判级", grilling_skill)
        self.assertIn("Prototype", grilling_skill)
        self.assertIn("红黄绿", eng_lenses)
        self.assertIn("最简基线", eng_lenses)
        self.assertIn("模式 C：创意交互原型（Prototype）", grill_modes)
        self.assertIn("设计参考蓝本", grill_modes)
        self.assertIn("Prototype", to_spec)
        self.assertIn("选定实现路线", to_spec)
        self.assertIn("Prototype", swarm_run)
        self.assertIn("选定实现路线", swarm_run)

    def test_swarm_run_integrator_neon_high_and_coordinator_boundaries(self) -> None:
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        route_b = swarm_run.split("### 路线 B", 1)[1].split("### 模型、端口与交付规则", 1)[0]
        model_rules = swarm_run.split("### 模型、端口与交付规则", 1)[1]

        self.assertIn("research", swarm_run)
        self.assertIn("文件路径、关键接口/符号与受影响测试", swarm_run)
        self.assertIn("integrator", route_b)
        self.assertIn("Neon High", route_b)
        self.assertIn("git -C <integrator_worktree> rev-parse HEAD", route_b)
        self.assertIn("git merge --ff-only <integrator_sha>", route_b)
        self.assertIn("严禁在合流提交落库前提前 `kill` 开发工位", route_b)
        self.assertIn("单文件、原因明确、几行即可改完且无需翻查大报错日志", route_b)
        self.assertIn("2 个及以上文件", route_b)
        self.assertIn("普通编码工位默认选用 `Hydrogen High`", model_rules)
        self.assertIn("合流集成工位 `integrator` 默认选用 `Neon High`", model_rules)

    def test_grilling_and_debug_fix_tiered_delegation_and_noise_control(self) -> None:
        grilling_skill = (REPO_ROOT / "skills" / "grilling" / "SKILL.md").read_text(encoding="utf-8")
        eng_lenses = (REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").read_text(encoding="utf-8")
        debug_skill = (REPO_ROOT / "skills" / "debug-fix" / "SKILL.md").read_text(encoding="utf-8")
        debug_playbook = (REPO_ROOT / "skills" / "debug-fix" / "references" / "debug-playbook.md").read_text(encoding="utf-8")

        for doc in (grilling_skill, eng_lenses):
            self.assertIn("3~4 个小文件", doc)
            self.assertIn("5 个业务文件", doc)
            self.assertIn("research", doc)
            self.assertIn("现状事实、关键文件路径与行号、与口述的矛盾点", doc)
            self.assertIn("增量核查", doc)

        for doc in (debug_skill, debug_playbook):
            self.assertIn("research", doc)
            self.assertIn("self", doc)
            self.assertIn("最小失败证据", doc)
            self.assertIn("最小失败堆栈", doc)
            self.assertIn("关键截图路径", doc)

        self.assertNotIn("/compact", debug_playbook)
        self.assertEqual(debug_skill.count("/compact"), 1)

    def test_grilling_terminal_readability_format_across_docs(self) -> None:
        grilling_skill = (REPO_ROOT / "skills" / "grilling" / "SKILL.md").read_text(encoding="utf-8")
        eng_lenses = (REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").read_text(encoding="utf-8")
        grill_modes = (REPO_ROOT / "skills" / "grilling" / "references" / "grill-modes.md").read_text(encoding="utf-8")

        for marker in (
            "纯清爽文字排版",
            "点选框",
            "中文括号",
            "### Q1 ·",
            "零标签短自然段",
            "建议：选 **<唯一推荐答案>** — <一句简短理由>",
            "多列长文 Markdown 表格",
            "水平分隔线",
            "摇摆建议",
            "分块摘要",
        ):
            self.assertIn(marker, grilling_skill)

        for marker in ("逐条分块列表", "多列长文 Markdown 表格", "禁用宽表格"):
            self.assertIn(marker, eng_lenses)

        self.assertIn("分块列表", grill_modes)
        self.assertIn("多列长文 Markdown 表格", grill_modes)
        self.assertNotIn("横向对比表", grill_modes)

        for doc in (grilling_skill, eng_lenses, grill_modes):
            self.assertNotIn("）**", doc)

    def test_validate_plugin_rejects_cjk_paren_before_bold_close(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        try:
            import validate_plugin
            with tempfile.TemporaryDirectory() as td:
                bad = Path(td) / "bad.md"
                bad.write_text("普通正文 **方案（说明）**：会出错\n行内代码 `**示例（说明）**` 放行\n```md\n**代码块（说明）**\n```\n", encoding="utf-8")
                hits = validate_plugin._scan_markdown_rules(bad, "skills/demo/SKILL.md", check_style=True)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn("cjk_paren_before_bold_close", hits[0])
        finally:
            sys.path.pop(0)

    def test_swarm_ship_skill_documents_base_worktree_and_nested_version_files(self) -> None:
        swarm_ship = (REPO_ROOT / "skills" / "swarm-ship" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("base_branch_worktree", swarm_ship)
        self.assertIn("一级子目录", swarm_ship)

    def test_swarm_run_reminds_isolated_workers_to_use_absolute_paths(self) -> None:
        swarm_run = (REPO_ROOT / "skills" / "swarm-run" / "SKILL.md").read_text(encoding="utf-8")
        route_b = swarm_run.split("### 路线 B", 1)[1].split("### 模型、端口与交付规则", 1)[0]

        self.assertIn('workspace:"branch"', route_b)
        self.assertIn("pwd", route_b)
        self.assertIn("read_file", route_b)
        self.assertIn("edit_file", route_b)
        self.assertIn("write_file", route_b)
        self.assertIn("绝对路径", route_b)
        self.assertIn("Spec: <abs_path>", route_b)


if __name__ == "__main__":
    unittest.main()
