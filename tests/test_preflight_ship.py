#!/usr/bin/env python3
"""Unit tests for skills/swarm-ship/scripts/preflight_ship.py."""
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
PREFLIGHT_SHIP_SCRIPT = REPO_ROOT / "skills" / "swarm-ship" / "scripts" / "preflight_ship.py"


def _run_py(
    script: Path,
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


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
            for blocker in data["blockers"]:
                self.assertTrue(blocker.get("fix"))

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
            blockers = json.loads(proc_dup.stdout)["blockers"]
            self.assertIn("TAG_ALREADY_EXISTS", {b["code"] for b in blockers})
            for blocker in blockers:
                self.assertTrue(blocker.get("fix"))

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

            proc_merge = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_merge.returncode, 0, proc_merge.stdout + proc_merge.stderr)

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

            (main_wt / "uncommitted.txt").unlink()
            proc_on_base = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(main_wt), "--mode", "release", "--base", "main", "--tag", "v0.4.0")
            self.assertEqual(proc_on_base.returncode, 0, proc_on_base.stdout + proc_on_base.stderr)
            self.assertEqual(json.loads(proc_on_base.stdout)["base_branch_worktree"], "")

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

    def test_reports_local_base_ahead_across_merge_release_and_pr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            origin = root / "origin.git"
            repo = root / "repo"
            repo.mkdir()
            self._init_repo_on_main(repo)

            subprocess.run(["git", "checkout", "-b", "feat/no-remote"], cwd=str(repo), check=True, capture_output=True)
            (repo / "nr.txt").write_text("nr\n", encoding="utf-8")
            self._commit_all(repo, "feat: no remote")
            proc_nr = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_nr.returncode, 0, proc_nr.stdout + proc_nr.stderr)
            nr_data = json.loads(proc_nr.stdout)
            self.assertEqual(nr_data["local_base_ahead"], 0)
            self.assertEqual(nr_data["remote_commits_ahead"], 0)

            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
            subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(repo), check=True, capture_output=True)

            subprocess.run(["git", "checkout", "-b", "feat/synced-base"], cwd=str(repo), check=True, capture_output=True)
            (repo / "s1.txt").write_text("1\n", encoding="utf-8")
            self._commit_all(repo, "feat: s1")
            (repo / "s2.txt").write_text("2\n", encoding="utf-8")
            self._commit_all(repo, "feat: s2")
            proc_synced = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_synced.returncode, 0, proc_synced.stdout + proc_synced.stderr)
            synced = json.loads(proc_synced.stdout)
            self.assertEqual(synced["commits_ahead"], 2)
            self.assertEqual(synced["remote_commits_ahead"], 2)
            self.assertEqual(synced["local_base_ahead"], 0)
            self.assertFalse(any("origin/main" in w for w in synced["warnings"]), synced["warnings"])

            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            for idx in range(3):
                (repo / f"m{idx}.txt").write_text(f"{idx}\n", encoding="utf-8")
                self._commit_all(repo, f"chore: local main {idx}")
            subprocess.run(["git", "checkout", "-b", "feat/ahead-base"], cwd=str(repo), check=True, capture_output=True)
            (repo / "f1.txt").write_text("f1\n", encoding="utf-8")
            self._commit_all(repo, "feat: f1")

            for mode, extra in (("merge", ()), ("release", ("--tag", "v0.4.0"))):
                proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", mode, *extra)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["status"], "READY")
                self.assertEqual(data["commits_ahead"], 1)
                self.assertEqual(data["remote_commits_ahead"], 4)
                self.assertEqual(data["local_base_ahead"], 3)
                self.assertTrue(
                    any("origin/main" in w and "3" in w for w in data["warnings"]),
                    data["warnings"],
                )

            proc_pr = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "pr")
            self.assertEqual(proc_pr.returncode, 2, proc_pr.stdout + proc_pr.stderr)
            pr_data = json.loads(proc_pr.stdout)
            self.assertEqual(pr_data["local_base_ahead"], 3)
            self.assertIn("LOCAL_BASE_AHEAD_OF_REMOTE", {b["code"] for b in pr_data["blockers"]})

            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            proc_tag = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "release", "--tag", "v0.4.0")
            self.assertEqual(proc_tag.returncode, 0, proc_tag.stdout + proc_tag.stderr)
            tag_data = json.loads(proc_tag.stdout)
            self.assertEqual(tag_data["status"], "READY")
            self.assertEqual(tag_data["commits_ahead"], 0)
            self.assertEqual(tag_data["local_base_ahead"], 3)
            self.assertEqual(tag_data["remote_commits_ahead"], 3)
            self.assertTrue(
                any("origin/main" in w and "3" in w for w in tag_data["warnings"]),
                tag_data["warnings"],
            )

    def test_detects_stacked_branches_and_avoids_false_positives(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            wt_old = root / "wt-old"
            repo.mkdir()
            self._init_repo_on_main(repo)

            # Branch at base commit with no new commits (must not be reported).
            subprocess.run(["git", "branch", "feat/at-base"], cwd=str(repo), check=True, capture_output=True)

            # Branch already merged into main (must not be reported).
            subprocess.run(["git", "checkout", "-b", "feat/merged"], cwd=str(repo), check=True, capture_output=True)
            (repo / "merged.txt").write_text("merged\n", encoding="utf-8")
            self._commit_all(repo, "feat: merged work")
            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "merge", "--ff-only", "feat/merged"], cwd=str(repo), check=True, capture_output=True)

            # Unrelated unmerged branch not reachable from HEAD (must not be reported).
            subprocess.run(["git", "checkout", "-b", "feat/unrelated"], cwd=str(repo), check=True, capture_output=True)
            (repo / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
            self._commit_all(repo, "feat: unrelated work")

            # Stacked branch chain: main -> feat/old-a (checked out in sibling worktree) -> feat/old-b -> feat/new.
            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(
                ["git", "worktree", "add", "-b", "feat/old-a", str(wt_old)],
                cwd=str(repo),
                check=True,
                capture_output=True,
            )
            (wt_old / "old_a.txt").write_text("a\n", encoding="utf-8")
            self._commit_all(wt_old, "feat: old a")

            subprocess.run(["git", "checkout", "-b", "feat/old-b", "feat/old-a"], cwd=str(repo), check=True, capture_output=True)
            (repo / "old_b.txt").write_text("b\n", encoding="utf-8")
            self._commit_all(repo, "feat: old b")

            subprocess.run(["git", "checkout", "-b", "feat/new", "feat/old-b"], cwd=str(repo), check=True, capture_output=True)
            (repo / "new.txt").write_text("new\n", encoding="utf-8")
            self._commit_all(repo, "feat: new")

            for mode, extra in (("merge", ()), ("release", ("--tag", "v0.4.0")), ("pr", ())):
                proc = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", mode, *extra)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["status"], "READY")
                self.assertEqual(data["stacked_branches"], ["feat/old-a", "feat/old-b"])
                self.assertTrue(
                    any("feat/old-a" in w and "feat/old-b" in w for w in data["warnings"]),
                    data["warnings"],
                )
                self.assertFalse(any(b.startswith("+") for b in data["stacked_branches"]))

            # Clean feature branch directly from main has no stacked branches.
            subprocess.run(["git", "checkout", "-b", "feat/clean", "main"], cwd=str(repo), check=True, capture_output=True)
            (repo / "clean.txt").write_text("clean\n", encoding="utf-8")
            self._commit_all(repo, "feat: clean")
            proc_clean = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge")
            self.assertEqual(proc_clean.returncode, 0, proc_clean.stdout + proc_clean.stderr)
            clean_data = json.loads(proc_clean.stdout)
            self.assertEqual(clean_data["stacked_branches"], [])
            self.assertFalse(any("unmerged local feature branch" in w for w in clean_data["warnings"]))

            # Release directly on main reports empty stacked_branches.
            subprocess.run(["git", "checkout", "main"], cwd=str(repo), check=True, capture_output=True)
            proc_main_rel = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "release", "--tag", "v0.4.0")
            self.assertEqual(proc_main_rel.returncode, 0, proc_main_rel.stdout + proc_main_rel.stderr)
            main_rel_data = json.loads(proc_main_rel.stdout)
            self.assertEqual(main_rel_data["status"], "READY")
            self.assertEqual(main_rel_data["stacked_branches"], [])
            self.assertFalse(any("unmerged local feature branch" in w for w in main_rel_data["warnings"]))

    def test_reviewed_sha_detects_post_review_commits_and_max_files_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            self._init_repo_on_main(repo)
            subprocess.run(["git", "checkout", "-b", "feat/review-check"], cwd=str(repo), check=True, capture_output=True)
            (repo / "a.txt").write_text("reviewed\n", encoding="utf-8")
            self._commit_all(repo, "feat: reviewed baseline")
            reviewed_sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(repo), check=True, capture_output=True, text=True
            ).stdout.strip()

            # When HEAD == reviewed_sha, zero unreviewed commits.
            proc_exact = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--reviewed-sha", reviewed_sha
            )
            self.assertEqual(proc_exact.returncode, 0, proc_exact.stdout + proc_exact.stderr)
            exact_data = json.loads(proc_exact.stdout)
            self.assertEqual(exact_data["reviewed_sha"], reviewed_sha)
            self.assertEqual(exact_data["unreviewed_commits_after_review"], [])
            self.assertEqual(exact_data["unreviewed_files_after_review"], [])
            self.assertFalse(any("unreviewed commit" in w for w in exact_data["warnings"]))

            # Add post-review commit touching 5 files and test both --reviewed-sha and --max-files.
            for idx in range(5):
                (repo / f"extra_{idx}.txt").write_text(f"v{idx}\n", encoding="utf-8")
            self._commit_all(repo, "hotfix: post-review addition")

            proc_unrev = _run_py(
                PREFLIGHT_SHIP_SCRIPT,
                "--cwd",
                str(repo),
                "--mode",
                "merge",
                "--reviewed-sha",
                reviewed_sha,
                "--max-files",
                "3",
            )
            self.assertEqual(proc_unrev.returncode, 0, proc_unrev.stdout + proc_unrev.stderr)
            unrev_data = json.loads(proc_unrev.stdout)
            self.assertEqual(unrev_data["unreviewed_commits_after_review"], ["hotfix: post-review addition"])
            self.assertEqual(len(unrev_data["unreviewed_files_after_review"]), 5)
            self.assertTrue(any("1 unreviewed commit" in w for w in unrev_data["warnings"]), unrev_data["warnings"])
            self.assertEqual(unrev_data["changed_files_total"], 6)
            self.assertTrue(unrev_data["changed_files_truncated"])
            self.assertEqual(len(unrev_data["changed_files"]), 3)
            self.assertTrue(any("truncated to first 3 of 6" in w for w in unrev_data["warnings"]), unrev_data["warnings"])

            # Invalid reviewed SHA emits a warning cleanly without crashing.
            proc_bad = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--reviewed-sha", "deadbeef1234"
            )
            self.assertEqual(proc_bad.returncode, 0, proc_bad.stdout + proc_bad.stderr)
            bad_data = json.loads(proc_bad.stdout)
            self.assertEqual(bad_data["reviewed_sha"], "")
            self.assertTrue(any("could not be resolved" in w for w in bad_data["warnings"]), bad_data["warnings"])

            # --max-files 0 returns full list without truncation.
            proc_unlim = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--max-files", "0")
            self.assertEqual(proc_unlim.returncode, 0, proc_unlim.stdout + proc_unlim.stderr)
            unlim_data = json.loads(proc_unlim.stdout)
            self.assertFalse(unlim_data["changed_files_truncated"])
            self.assertEqual(len(unlim_data["changed_files"]), 6)

            # Negative --max-files is blocked with exit 2 and actionable fix.
            proc_neg = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--max-files", "-1")
            self.assertEqual(proc_neg.returncode, 2, proc_neg.stdout + proc_neg.stderr)
            neg_data = json.loads(proc_neg.stdout)
            self.assertEqual(neg_data["status"], "BLOCKED")
            self.assertEqual(neg_data["blockers"][0]["code"], "INVALID_MAX_FILES")
            self.assertTrue(neg_data["blockers"][0].get("fix"))

            # Non-ancestor --reviewed-sha emits a clear warning.
            subprocess.run(["git", "checkout", "-b", "feat/other", "main"], cwd=str(repo), check=True, capture_output=True)
            (repo / "other.txt").write_text("other\n", encoding="utf-8")
            self._commit_all(repo, "feat: other branch")
            other_sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(repo), check=True, capture_output=True, text=True
            ).stdout.strip()
            subprocess.run(["git", "checkout", "feat/review-check"], cwd=str(repo), check=True, capture_output=True)
            proc_non_anc = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--reviewed-sha", other_sha
            )
            self.assertEqual(proc_non_anc.returncode, 0, proc_non_anc.stdout + proc_non_anc.stderr)
            non_anc_data = json.loads(proc_non_anc.stdout)
            self.assertTrue(any("not an ancestor" in w for w in non_anc_data["warnings"]), non_anc_data["warnings"])

            # Empty-message commit after reviewed SHA still triggers unreviewed warning.
            head_before_empty = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(repo), check=True, capture_output=True, text=True
            ).stdout.strip()
            (repo / "silent.txt").write_text("silent\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(
                ["git", "commit", "--allow-empty-message", "-m", ""], cwd=str(repo), check=True, capture_output=True
            )
            proc_empty_msg = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--reviewed-sha", head_before_empty
            )
            self.assertEqual(proc_empty_msg.returncode, 0, proc_empty_msg.stdout + proc_empty_msg.stderr)
            empty_msg_data = json.loads(proc_empty_msg.stdout)
            self.assertIn("A\tsilent.txt", empty_msg_data["unreviewed_files_after_review"])
            self.assertTrue(any("1 unreviewed commit" in w for w in empty_msg_data["warnings"]), empty_msg_data["warnings"])

        # Remote changed files truncation emits warning consistently even when changed_files is not truncated.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            origin = root / "origin.git"
            repo = root / "repo"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
            repo.mkdir()
            self._init_repo_on_main(repo)
            subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(repo), check=True, capture_output=True)
            for idx in range(5):
                (repo / f"main_{idx}.txt").write_text(f"{idx}\n", encoding="utf-8")
            self._commit_all(repo, "chore: local main batch")
            subprocess.run(["git", "checkout", "-b", "feat/small"], cwd=str(repo), check=True, capture_output=True)
            (repo / "feat_only.txt").write_text("f\n", encoding="utf-8")
            self._commit_all(repo, "feat: one file")

            proc_rem = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--max-files", "3")
            self.assertEqual(proc_rem.returncode, 0, proc_rem.stdout + proc_rem.stderr)
            rem_data = json.loads(proc_rem.stdout)
            self.assertFalse(rem_data["changed_files_truncated"])
            self.assertTrue(rem_data["remote_changed_files_truncated"])
            self.assertEqual(rem_data["remote_changed_files_total"], 6)
            self.assertEqual(len(rem_data["remote_changed_files"]), 3)
            self.assertTrue(
                any("Remote changed file list truncated to first 3 of 6" in w for w in rem_data["warnings"]),
                rem_data["warnings"],
            )

    def test_spec_integration_latest_reviewed_sha_warnings_detail_block_and_record_ship(self) -> None:
        spec_hub_script = REPO_ROOT / "scripts" / "spec_hub.py"
        conv_main = "aaaaaaaa-1111-4111-8111-111111111111"
        conv_sub = "bbbbbbbb-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            repo = root / "ship-repo"
            repo.mkdir()
            self._init_repo_on_main(repo)
            subprocess.run(["git", "checkout", "-b", "feat/spec-ship"], cwd=str(repo), check=True, capture_output=True)
            (repo / "c1.txt").write_text("v1\n", encoding="utf-8")
            self._commit_all(repo, "feat: round 1")
            sha1 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), check=True, capture_output=True, text=True).stdout.strip()
            (repo / "c2.txt").write_text("v2\n", encoding="utf-8")
            self._commit_all(repo, "feat: round 2")
            sha2 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), check=True, capture_output=True, text=True).stdout.strip()

            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("AGY_SPEC_ROOT", "ANTIGRAVITY_BRAIN_ROOT", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")
            }
            env["HOME"] = str(root)
            env["AGY_SPEC_ROOT"] = str(spec_root)
            env["ANTIGRAVITY_CONVERSATION_ID"] = conv_main
            env["ANTIGRAVITY_ROOT_CONVERSATION_ID"] = conv_main

            p_init = _run_py(spec_hub_script, "init", "--cwd", str(repo), "--slug", "ship-feature", env=env)
            self.assertEqual(p_init.returncode, 0, p_init.stdout + p_init.stderr)
            spec_id = json.loads(p_init.stdout)["spec_id"]
            spec_path = Path(json.loads(p_init.stdout)["path"])

            # Fill and finalize spec before recording reviewed commits
            s_lines = spec_path.read_text(encoding="utf-8").splitlines()
            spec_path.write_text(
                "\n".join(s_lines[:4])
                + "\n## 背景与痛点\n- 发版前需核对已审提交\n## 期望行为与场景\n- 预检自动校验最新审查指纹\n"
                + "\n---\n## Agent 执行契约\n- [ ] 发版预检单测通过\n",
                encoding="utf-8",
            )
            p_fin = _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "grill", "--status", "ready", env=env)
            self.assertEqual(p_fin.returncode, 0, p_fin.stdout + p_fin.stderr)

            # Modifying a finalized v2 Spec BEFORE any reviewed record is recorded must block preflight_ship even with CLI --reviewed-sha
            orig_ready_text = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(orig_ready_text.replace("预检自动校验最新审查指纹", "临时偷偷篡改需求正文"), encoding="utf-8")
            p_mod_block = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--spec", spec_id, "--reviewed-sha", sha2, env=env
            )
            self.assertEqual(p_mod_block.returncode, 2, p_mod_block.stdout + p_mod_block.stderr)
            mod_data = json.loads(p_mod_block.stdout)
            self.assertIn("SPEC_MODIFIED_AFTER_FINALIZE", {b["code"] for b in mod_data["blockers"]})
            self.assertTrue(mod_data["spec"]["spec_modified_since_ready"])
            # Restore finalized content before continuing
            spec_path.write_text(orig_ready_text, encoding="utf-8")

            # Multi-round records: run(sha1) -> rework(no sha) -> run(sha2) -> detail-grill(no sha) -> retro(no sha)
            _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "run", "--reviewed-sha", sha1[:8], env=env)
            _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "rework", "--note", "rework note", env=env)
            _run_py(
                spec_hub_script,
                "record",
                "--ref",
                spec_id,
                "--stage",
                "run",
                "--reviewed-sha",
                sha2[:8],
                "--deferred",
                "P2-1: polish copy later",
                env=env,
            )
            _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "detail-grill", "--note", "detail done", env=env)
            _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "retro", "--note", "retro done", env=env)

            # preflight --spec picks sha2 (latest non-empty reviewed_sha), ignoring trailing entries without SHA, and carries deferred notes
            p_pre = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--spec", spec_id, env=env)
            self.assertEqual(p_pre.returncode, 0, p_pre.stdout + p_pre.stderr)
            pre_data = json.loads(p_pre.stdout)
            self.assertEqual(pre_data["reviewed_sha"], sha2)
            self.assertEqual(pre_data["unreviewed_commits_after_review"], [])
            self.assertEqual(pre_data["spec"]["spec_id"], spec_id)
            self.assertEqual(pre_data["spec"]["unresolved_todos"], 0)
            self.assertFalse(pre_data["spec"]["review_stale"])
            self.assertIn("P2-1: polish copy later", pre_data["spec"]["deferred_notes"])

            # Explicit --reviewed-sha overrides --spec reviewed_sha
            p_override = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--spec", spec_id, "--reviewed-sha", sha1, env=env
            )
            self.assertEqual(p_override.returncode, 0, p_override.stdout + p_override.stderr)
            ov_data = json.loads(p_override.stdout)
            self.assertEqual(ov_data["reviewed_sha"], sha1)
            self.assertEqual(len(ov_data["unreviewed_commits_after_review"]), 1)

            # Substantive edit to Spec body invalidates old review -> BLOCKED with STALE_REVIEW_AFTER_SPEC_CHANGE
            cur_text = spec_path.read_text(encoding="utf-8")
            human_p, sep, foot_p = cur_text.partition("\n\n---\n## Dev Loop")
            spec_path.write_text(
                human_p
                + "\n> [!QUESTION] Open ship question?\n"
                + "- TODO: Fill missing rollback step\n"
                + "```markdown\n- TODO: inside fence must be ignored\n```\n"
                + sep
                + foot_p,
                encoding="utf-8",
            )
            _run_py(spec_hub_script, "detail", "--main", spec_id, "--topic", "edge-cases", env=env)
            p_warn = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--spec", spec_id, env=env)
            self.assertEqual(p_warn.returncode, 2, p_warn.stdout + p_warn.stderr)
            w_data = json.loads(p_warn.stdout)
            self.assertIn("STALE_REVIEW_AFTER_SPEC_CHANGE", {b["code"] for b in w_data["blockers"]})
            self.assertTrue(w_data["spec"]["review_stale"])
            self.assertEqual(w_data["spec"]["unresolved_questions"], 1)
            self.assertEqual(w_data["spec"]["unresolved_todos"], 1)
            self.assertEqual(w_data["spec"]["draft_details"], ["edge-cases"])
            self.assertTrue(any("unresolved > [!QUESTION]" in w for w in w_data["warnings"]), w_data["warnings"])
            self.assertTrue(any("unresolved TODO:" in w for w in w_data["warnings"]), w_data["warnings"])
            self.assertTrue(any("draft detail page" in w for w in w_data["warnings"]), w_data["warnings"])

            # Shipping a detail page directly is blocked with exit 2 and actionable fix
            p_det_block = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--mode", "merge", "--spec", f"{spec_id}/details/edge-cases", env=env
            )
            self.assertEqual(p_det_block.returncode, 2)
            det_block = json.loads(p_det_block.stdout)
            self.assertIn("DETAIL_SPEC_NOT_SHIPPABLE", {b["code"] for b in det_block["blockers"]})
            self.assertTrue(any(spec_id in b["fix"] for b in det_block["blockers"]))

            # --record-ship records shipped status & [!SUCCESS] callout; subagent blocked with code + fix
            sub_env = {**env, "ANTIGRAVITY_CONVERSATION_ID": conv_sub, "ANTIGRAVITY_ROOT_CONVERSATION_ID": conv_main}
            p_sub_ship = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--record-ship", "--spec", spec_id, "--shipped", "v0.9.0", env=sub_env
            )
            self.assertEqual(p_sub_ship.returncode, 2)
            sub_err = json.loads(p_sub_ship.stdout)
            self.assertEqual(sub_err.get("code"), "SUBAGENT_WRITE_FORBIDDEN")
            self.assertTrue(sub_err.get("fix"))

            # Nonexistent --cwd returns exit 2 + INVALID_CWD + fix in both preflight and --record-ship modes
            missing_cwd = root / "nonexistent-ship-dir"
            p_bad_cwd = _run_py(PREFLIGHT_SHIP_SCRIPT, "--cwd", str(missing_cwd), "--mode", "merge", env=env)
            self.assertEqual(p_bad_cwd.returncode, 2)
            bad_cwd_data = json.loads(p_bad_cwd.stdout)
            self.assertEqual(bad_cwd_data["blockers"][0]["code"], "INVALID_CWD")
            self.assertTrue(bad_cwd_data["blockers"][0].get("fix"))

            p_bad_rec_cwd = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(missing_cwd), "--record-ship", "--spec", spec_id, env=env
            )
            self.assertEqual(p_bad_rec_cwd.returncode, 2)
            bad_rec_data = json.loads(p_bad_rec_cwd.stdout)
            self.assertEqual(bad_rec_data.get("code"), "INVALID_CWD")
            self.assertTrue(bad_rec_data.get("fix"))

            # Stale review blocks --record-ship until spec is re-finalized and re-reviewed
            p_stale_ship = _run_py(
                PREFLIGHT_SHIP_SCRIPT, "--cwd", str(repo), "--record-ship", "--spec", spec_id, "--shipped", "v0.9.0", env=env
            )
            self.assertEqual(p_stale_ship.returncode, 2)
            self.assertEqual(json.loads(p_stale_ship.stdout).get("code"), "STALE_REVIEW_AFTER_SPEC_CHANGE")

            # Finalize detail, remove QUESTION/TODO, re-finalize spec and re-record review -> --record-ship succeeds
            det_edge = spec_path.parent / "details" / "edge-cases.md"
            de_lines = det_edge.read_text(encoding="utf-8").splitlines()
            det_edge.write_text(
                "\n".join(de_lines[:4])
                + "\n## 承接主 Spec 边界\n"
                + f"- 主 Spec: {spec_id} ([spec.md](../spec.md))\n"
                + "## 细化场景与行为\n- 覆盖所有边界分支\n",
                encoding="utf-8",
            )
            self.assertEqual(
                _run_py(spec_hub_script, "detail-done", "--ref", f"{spec_id}/details/edge-cases", env=env).returncode, 0
            )
            cleaned = (
                spec_path.read_text(encoding="utf-8")
                .replace("\n> [!QUESTION] Open ship question?\n", "\n")
                .replace("- TODO: Fill missing rollback step\n", "")
            )
            spec_path.write_text(cleaned, encoding="utf-8")
            self.assertEqual(
                _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "rework", "--status", "ready", env=env).returncode,
                0,
            )
            self.assertEqual(
                _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "run", "--reviewed-sha", sha2[:8], env=env).returncode,
                0,
            )

            p_rec_ship = _run_py(
                PREFLIGHT_SHIP_SCRIPT,
                "--cwd",
                str(repo),
                "--record-ship",
                "--spec",
                spec_id,
                "--shipped",
                "v0.9.0",
                "--note",
                "merged to main",
                env=env,
            )
            self.assertEqual(p_rec_ship.returncode, 0, p_rec_ship.stdout + p_rec_ship.stderr)
            rec_data = json.loads(p_rec_ship.stdout)
            self.assertEqual(rec_data["spec_status"], "shipped")
            self.assertIn("> [!SUCCESS] 已交付", spec_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
