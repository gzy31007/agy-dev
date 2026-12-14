#!/usr/bin/env python3
"""Unit tests for agy-dev scripts and plugin validation."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTRACT_SCRIPT = REPO_ROOT / "skills" / "swarm-retro" / "scripts" / "extract_friction.py"
SCAN_SCRIPT = REPO_ROOT / "skills" / "swarm-migrate" / "scripts" / "scan_devloop.py"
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


class ValidatePluginTests(unittest.TestCase):
    def test_validate_plugin_skip_agy_passes(self) -> None:
        proc = _run_py(VALIDATE_SCRIPT, "--root", str(REPO_ROOT), "--skip-agy")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_five_skills_grilling_refs_and_readme_table(self) -> None:
        skill_names = {p.name for p in (REPO_ROOT / "skills").iterdir() if p.is_dir()}
        self.assertEqual(skill_names, {"grilling", "swarm-migrate", "swarm-retro", "swarm-run", "to-spec"})
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| `/agy-dev:grilling` |", readme)
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "grill-modes.md").is_file())


if __name__ == "__main__":
    unittest.main()
