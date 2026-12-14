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


class ValidatePluginTests(unittest.TestCase):
    def test_validate_plugin_skip_agy_passes(self) -> None:
        proc = _run_py(VALIDATE_SCRIPT, "--root", str(REPO_ROOT), "--skip-agy")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_eight_skills_refs_readme_and_lint_sync(self) -> None:
        skill_names = {p.name for p in (REPO_ROOT / "skills").iterdir() if p.is_dir()}
        self.assertEqual(
            skill_names,
            {"create-verification", "grilling", "skill-authoring", "swarm-migrate", "swarm-retro", "swarm-run", "swarm-ship", "to-spec"},
        )
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| `/agy-dev:grilling` |", readme)
        self.assertIn("| `/agy-dev:create-verification` |", readme)
        self.assertIn("| `/agy-dev:swarm-ship` |", readme)
        self.assertIn("| `/agy-dev:skill-authoring` |", readme)
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "engineering-lenses.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "grilling" / "references" / "grill-modes.md").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "create-verification" / "assets" / "verification-template.md").is_file())
        self.assertTrue(VERIFY_SOP_SCRIPT.is_file())
        self.assertTrue(PREFLIGHT_SHIP_SCRIPT.is_file())
        root_lint = (REPO_ROOT / "scripts" / "lint_skill.py").read_bytes()
        skill_lint = (REPO_ROOT / "skills" / "skill-authoring" / "scripts" / "lint_skill.py").read_bytes()
        self.assertEqual(root_lint, skill_lint)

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


if __name__ == "__main__":
    unittest.main()
