#!/usr/bin/env python3
"""Unit tests for scripts/spec_hub.py and thin skill spec_cli.py wrappers."""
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
SPEC_HUB_SCRIPT = REPO_ROOT / "scripts" / "spec_hub.py"
SPEC_GRILL_CLI = REPO_ROOT / "skills" / "spec-grill" / "scripts" / "spec_cli.py"
TO_SPEC_CLI = REPO_ROOT / "skills" / "to-spec" / "scripts" / "spec_cli.py"
DEBUG_FIX_CLI = REPO_ROOT / "skills" / "debug-fix" / "scripts" / "spec_cli.py"


def _run_py(
    script: Path,
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = dict(os.environ) if env is None else dict(env)
    merged_env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        env=merged_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _clean_env(home: Path, *, conv_id: str = "", root_id: str = "", spec_root: Path | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("AGY_SPEC_ROOT", "ANTIGRAVITY_BRAIN_ROOT", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")
    }
    env["HOME"] = str(home)
    if conv_id:
        env["ANTIGRAVITY_CONVERSATION_ID"] = conv_id
    if root_id:
        env["ANTIGRAVITY_ROOT_CONVERSATION_ID"] = root_id
    if spec_root is not None:
        env["AGY_SPEC_ROOT"] = str(spec_root)
    return env


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)


class SpecHubTests(unittest.TestCase):
    def test_multi_profile_real_home_normalization_and_cross_profile_brain_fallback(self) -> None:
        conv_main = "11111111-1111-4111-8111-111111111111"
        conv_other_profile = "22222222-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            real_home = Path(td)
            prof3_home = real_home / ".agy-profiles" / "3"
            prof2_brain = real_home / ".agy-profiles" / "2" / ".gemini" / "antigravity-cli" / "brain"
            prof3_home.mkdir(parents=True)
            legacy_spec = prof2_brain / conv_other_profile / "spec.md"
            legacy_spec.parent.mkdir(parents=True)
            legacy_spec.write_text(f"<!-- agy-source-sessions: {conv_other_profile} -->\n# Legacy\n", encoding="utf-8")

            work_dir = real_home / "demo-project"
            work_dir.mkdir()
            env = _clean_env(prof3_home, conv_id=conv_main, root_id=conv_main)

            proc_init = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "cache-layer", "--date", "2026-12-29", env=env)
            self.assertEqual(proc_init.returncode, 0, proc_init.stdout + proc_init.stderr)
            created = json.loads(proc_init.stdout)
            expected_path = (real_home / ".agy-specs" / "demo-project" / "2026-12-29-cache-layer" / "spec.md").resolve()
            self.assertEqual(Path(created["path"]), expected_path)
            self.assertEqual(created["spec_id"], "11111111")

            # Profile 3 can also resolve legacy brain spec under Profile 2 via real-home normalization
            proc_res = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", "22222222", "--cwd", str(work_dir), env=env)
            self.assertEqual(proc_res.returncode, 0, proc_res.stdout + proc_res.stderr)
            res = json.loads(proc_res.stdout)
            self.assertEqual(Path(res["path"]), legacy_spec.resolve())
            self.assertEqual(res["source"], "brain")

    def test_subagent_write_guard_blocks_all_write_commands_and_allows_reads(self) -> None:
        main_id = "aaaaaaaa-1111-4111-8111-111111111111"
        sub_id = "bbbbbbbb-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            work_dir = root / "my-app"
            work_dir.mkdir()

            main_env = _clean_env(root, conv_id=main_id, root_id=main_id, spec_root=spec_root)
            sub_env = _clean_env(root, conv_id=sub_id, root_id=main_id, spec_root=spec_root)

            p_a = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "alpha", env=main_env)
            self.assertEqual(p_a.returncode, 0, p_a.stdout + p_a.stderr)
            id_a = json.loads(p_a.stdout)["spec_id"]

            p_b = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "beta", env=main_env)
            self.assertEqual(p_b.returncode, 0, p_b.stdout + p_b.stderr)
            id_b = json.loads(p_b.stdout)["spec_id"]
            # Second spec in the same session auto-allocates a non-colliding random 8-char hex ID
            self.assertNotEqual(id_a, id_b)

            p_det = _run_py(SPEC_HUB_SCRIPT, "detail", "--main", id_a, "--topic", "auth", env=main_env)
            self.assertEqual(p_det.returncode, 0, p_det.stdout + p_det.stderr)

            # Subagent read commands succeed
            self.assertEqual(_run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", id_a, env=sub_env).returncode, 0)
            self.assertEqual(_run_py(SPEC_HUB_SCRIPT, "list", "--cwd", str(work_dir), env=sub_env).returncode, 0)

            # All 5 subagent write commands fail with exit 2 and actionable fix
            write_cmds = [
                ("init", "--cwd", str(work_dir), "--slug", "illegal"),
                ("detail", "--main", id_a, "--topic", "illegal"),
                ("detail-done", "--ref", f"{id_a}/details/auth"),
                ("link", "--from", id_b, "--to", id_a, "--rel", "extends"),
                ("record", "--ref", id_a, "--stage", "run", "--note", "illegal"),
            ]
            for cmd in write_cmds:
                proc = _run_py(SPEC_HUB_SCRIPT, *cmd, env=sub_env)
                self.assertEqual(proc.returncode, 2, f"{cmd}: {proc.stdout}")
                data = json.loads(proc.stdout)
                self.assertEqual(data.get("code"), "SUBAGENT_WRITE_FORBIDDEN")
                self.assertTrue(data.get("fix"))

    def test_in_repo_guard_blocks_default_placement_and_allows_explicit_override(self) -> None:
        conv_id = "cccccccc-1111-4111-8111-111111111111"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "public-repo"
            _init_git_repo(repo)
            env = _clean_env(root, conv_id=conv_id, root_id=conv_id)

            # Default/spec-root inside Git repo is blocked with exit 2
            p_blocked = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(repo),
                "--spec-root",
                str(repo / "specs"),
                "--slug",
                "secret-plan",
                env=env,
            )
            self.assertEqual(p_blocked.returncode, 2, p_blocked.stdout + p_blocked.stderr)
            blocked = json.loads(p_blocked.stdout)
            self.assertEqual(blocked.get("code"), "IN_REPO_FORBIDDEN")
            self.assertTrue(blocked.get("fix"))

            # Explicit --allow-in-repo works
            p_allow = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(repo),
                "--spec-root",
                str(repo / "specs"),
                "--slug",
                "allowed-plan",
                "--allow-in-repo",
                env=env,
            )
            self.assertEqual(p_allow.returncode, 0, p_allow.stdout + p_allow.stderr)

            # Explicit custom external --path works cleanly
            ext_path = root / "external-notes" / "custom-spec.md"
            p_ext = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(repo), "--path", str(ext_path), env=env)
            self.assertEqual(p_ext.returncode, 0, p_ext.stdout + p_ext.stderr)
            self.assertTrue(ext_path.is_file())
            self.assertEqual(json.loads(p_ext.stdout)["warnings"], [])

    def test_detail_dual_entry_sidecar_isolation_atomic_signback_and_question_scan(self) -> None:
        main_sess = "10101010-1111-4111-8111-111111111111"
        side_sess_1 = "20202020-2222-4222-8222-222222222222"
        side_sess_2 = "30303030-3333-4333-8333-333333333333"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            work_dir = root / "proj-x"
            work_dir.mkdir()
            env_main = _clean_env(root, conv_id=main_sess, root_id=main_sess, spec_root=spec_root)
            env_side1 = _clean_env(root, conv_id=side_sess_1, root_id=side_sess_1, spec_root=spec_root)
            env_side2 = _clean_env(root, conv_id=side_sess_2, root_id=side_sess_2, spec_root=spec_root)

            # Main session creates Spec
            p_init = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "payments", env=env_main)
            self.assertEqual(p_init.returncode, 0, p_init.stdout + p_init.stderr)
            spec_info = json.loads(p_init.stdout)
            main_id = spec_info["spec_id"]
            main_path = Path(spec_info["path"])

            # Entry 1: Main session spawns placeholder -> registers status:draft on main Spec
            p_d1 = _run_py(
                SPEC_HUB_SCRIPT, "detail", "--main", main_id, "--topic", "retry-policy", "--summary", "Idempotent retries", env=env_main
            )
            self.assertEqual(p_d1.returncode, 0, p_d1.stdout + p_d1.stderr)
            d1 = json.loads(p_d1.stdout)
            self.assertEqual(d1["status"], "CREATED")
            self.assertTrue(d1["main_touched"])
            self.assertIn("- [retry-policy](details/retry-policy.md) | status:draft", main_path.read_text(encoding="utf-8"))

            main_snapshot_before_sidecar = main_path.read_bytes()

            # Entry 2a: Sidecar session resumes existing detail -> ZERO touch to main spec.md
            p_resume = _run_py(SPEC_HUB_SCRIPT, "detail", "--ref", f"{main_id}/details/retry-policy", env=env_side1)
            self.assertEqual(p_resume.returncode, 0, p_resume.stdout + p_resume.stderr)
            resumed = json.loads(p_resume.stdout)
            self.assertEqual(resumed["status"], "RESUMED")
            self.assertFalse(resumed["main_touched"])
            self.assertEqual(main_path.read_bytes(), main_snapshot_before_sidecar)

            # Entry 2b: Different sidecar session creates brand new detail -> auto-sidecar ZERO touch to main spec.md
            p_d2 = _run_py(SPEC_HUB_SCRIPT, "detail", "--ref", f"{main_id}/details/webhook-sig", env=env_side2)
            self.assertEqual(p_d2.returncode, 0, p_d2.stdout + p_d2.stderr)
            d2 = json.loads(p_d2.stdout)
            self.assertEqual(d2["status"], "CREATED")
            self.assertFalse(d2["main_touched"])
            self.assertEqual(main_path.read_bytes(), main_snapshot_before_sidecar)

            # Add > [!QUESTION] in detail + fenced code block false-positive in main Spec
            detail1_path = Path(d1["path"])
            detail1_path.write_text(
                detail1_path.read_text(encoding="utf-8") + "\n> [!QUESTION] Should max retries be 3 or 5?\n",
                encoding="utf-8",
            )
            main_human_marker = "\n## Code Example\n```markdown\n> [!QUESTION] inside code fence must be ignored\n```\n"
            main_text = main_path.read_text(encoding="utf-8")
            # Insert code fence into human section above ---
            human_part, sep, footer_part = main_text.partition("\n\n---\n")
            main_path.write_text(human_part + main_human_marker + sep + footer_part, encoding="utf-8")

            # Resolve main Spec reports 1 real question (ignoring code fence) and 2 draft details + warnings
            p_check = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", main_id, env=env_main)
            self.assertEqual(p_check.returncode, 0, p_check.stdout + p_check.stderr)
            checked = json.loads(p_check.stdout)
            self.assertEqual(checked["unresolved_questions"], 1)
            self.assertEqual([d["topic"] for d in checked["draft_details"]], ["retry-policy", "webhook-sig"])
            self.assertEqual(len(checked["warnings"]), 2)

            # Finalize detail 1 after removing question and replacing template placeholders; main Spec human body stays byte-identical
            d1_lines = detail1_path.read_text(encoding="utf-8").splitlines()
            detail1_path.write_text(
                "\n".join(d1_lines[:4])
                + "\n## 承接主 Spec 边界\n"
                + f"- 主 Spec: {main_id} ([spec.md](../spec.md))\n"
                + "## 细化场景与行为\n"
                + "- 失败后按指数退避最多重试 3 次, 超限告警\n"
                + "## 约束与验收 (选填)\n"
                + "- 单次退避不超过 30s\n",
                encoding="utf-8",
            )
            human_before = main_path.read_text(encoding="utf-8").split("\n\n---\n", 1)[0].split("\n", 2)[2]
            p_done = _run_py(
                SPEC_HUB_SCRIPT, "detail-done", "--ref", f"{main_id}/details/retry-policy", "--note", "Locked exponential backoff", env=env_side1
            )
            self.assertEqual(p_done.returncode, 0, p_done.stdout + p_done.stderr)
            done_data = json.loads(p_done.stdout)
            self.assertEqual(done_data["detail_status"], "done")

            main_after_text = main_path.read_text(encoding="utf-8")
            human_after = main_after_text.split("\n\n---\n", 1)[0].split("\n", 2)[2]
            self.assertEqual(human_after, human_before)
            self.assertIn("- [retry-policy](details/retry-policy.md) | status:done", main_after_text)
            self.assertIn("[detail-grill]", main_after_text)
            self.assertIn(side_sess_1, main_after_text.splitlines()[0])

            # Detail page status callout updated to [!DONE]
            self.assertIn("> [!DONE] 附页定稿", detail1_path.read_text(encoding="utf-8"))

            # Resolving detail ref directly returns kind=detail with main_spec_id
            p_res_det = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", f"{main_id}/details/retry-policy", env=env_main)
            self.assertEqual(p_res_det.returncode, 0, p_res_det.stdout + p_res_det.stderr)
            res_det = json.loads(p_res_det.stdout)
            self.assertEqual(res_det["kind"], "detail")
            self.assertEqual(res_det["main_spec_id"], main_id)
            self.assertEqual(res_det["status"], "done")

    def test_bidirectional_links_idempotent_and_zero_old_human_body_change(self) -> None:
        s1 = "40404040-1111-4111-8111-111111111111"
        s2 = "50505050-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            work_dir = root / "proj-link"
            work_dir.mkdir()
            env1 = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)
            env2 = _clean_env(root, conv_id=s2, root_id=s2, spec_root=spec_root)

            p_old = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "auth-v1", "--date", "2026-12-01", env=env1)
            self.assertEqual(p_old.returncode, 0, p_old.stdout + p_old.stderr)
            old_info = json.loads(p_old.stdout)
            old_path = Path(old_info["path"])
            old_id = old_info["spec_id"]
            old_human_body_before = "\n".join(old_path.read_text(encoding="utf-8").splitlines()[2:])

            # Create new spec linked to old spec via init --link
            p_new = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(work_dir),
                "--slug",
                "auth-bugfix",
                "--date",
                "2026-12-29",
                "--link",
                old_id,
                "--rel",
                "bugfix",
                env=env2,
            )
            self.assertEqual(p_new.returncode, 0, p_new.stdout + p_new.stderr)
            new_info = json.loads(p_new.stdout)
            new_path = Path(new_info["path"])
            new_id = new_info["spec_id"]

            # Run link again -> strictly idempotent
            p_dup = _run_py(SPEC_HUB_SCRIPT, "link", "--from", new_id, "--to", old_id, "--rel", "bugfix", env=env2)
            self.assertEqual(p_dup.returncode, 0, p_dup.stdout + p_dup.stderr)

            old_text = old_path.read_text(encoding="utf-8")
            new_text = new_path.read_text(encoding="utf-8")
            self.assertEqual(old_text.count(f"[<- bugfix] {new_id}"), 1)
            self.assertEqual(new_text.count(f"[-> bugfix] {old_id}"), 1)
            self.assertIn("../2026-12-29-auth-bugfix/spec.md", old_text)
            self.assertIn("../2026-12-01-auth-v1/spec.md", new_text)
            self.assertIn(f"links={new_id}", old_text.splitlines()[1])
            self.assertIn(f"links={old_id}", new_text.splitlines()[1])

            # Old spec human body is 100% byte-identical
            old_human_after = "\n".join(old_text.split("\n\n---\n", 1)[0].splitlines()[2:])
            self.assertEqual(old_human_after, old_human_body_before)

            # Self-link rejected with exit 2
            p_self = _run_py(SPEC_HUB_SCRIPT, "link", "--from", old_id, "--to", old_id, env=env2)
            self.assertEqual(p_self.returncode, 2)
            self.assertTrue(json.loads(p_self.stdout).get("fix"))

    def test_legacy_brain_writeback_and_deleted_status_callout_preserve_human_bytes(self) -> None:
        s1 = "60606060-1111-4111-8111-111111111111"
        s2 = "70707070-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            brain = root / "brain"
            legacy_path = brain / s1 / "spec.md"
            legacy_path.parent.mkdir(parents=True)
            # Legacy spec with NO agy-spec-meta, NO status callout, and NO footer
            human_body = "# Legacy Custom Spec\n## Goal\n- Keep every single byte untouched!\n  - Including indentation &   trailing spaces\n"
            legacy_path.write_text(f"<!-- agy-source-sessions: {s1} -->\n{human_body}", encoding="utf-8")

            env = _clean_env(root, conv_id=s2, root_id=s2)
            p_rec = _run_py(
                SPEC_HUB_SCRIPT,
                "record",
                "--ref",
                "60606060",
                "--brain-root",
                str(brain),
                "--stage",
                "run",
                "--branch",
                "feat/legacy",
                "--reviewed-sha",
                "abcd1234",
                "--note",
                "all tests pass",
                env=env,
            )
            self.assertEqual(p_rec.returncode, 0, p_rec.stdout + p_rec.stderr)
            after = legacy_path.read_text(encoding="utf-8")
            head_and_human, footer = after.split("\n\n---\n", 1)
            lines = head_and_human.splitlines()
            self.assertEqual(lines[0], f"<!-- agy-source-sessions: {s1},{s2} -->")
            # Human body after line 1 is 100% byte-identical (no forced callout inserted)
            self.assertEqual("\n".join(lines[1:]) + "\n", human_body)
            self.assertIn("## Dev Loop 交接记录", footer)
            self.assertIn("reviewed:abcd1234", footer)

            # Now test a hub spec where status callout IS present -> fill, finalize, review, ship cleanly
            spec_root = root / "specs"
            work_dir = root / "proj-status"
            work_dir.mkdir()
            env_hub = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)
            p_init = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "status-flow", env=env_hub)
            hub_path = Path(json.loads(p_init.stdout)["path"])
            hub_id = json.loads(p_init.stdout)["spec_id"]
            h_lines = hub_path.read_text(encoding="utf-8").splitlines()
            hub_path.write_text(
                "\n".join(h_lines[:4])
                + "\n## 背景与痛点\n- 状态流转需要明确边界\n"
                + "## 期望行为与场景\n- 当定稿并审查通过后状态依次流转\n"
                + "\n---\n## Agent 执行契约\n- [ ] 状态流转单测通过\n",
                encoding="utf-8",
            )
            p_ready = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", hub_id, "--stage", "grill", "--status", "ready", env=env_hub)
            self.assertEqual(p_ready.returncode, 0, p_ready.stdout + p_ready.stderr)
            # Capture everything after the status callout line (excluding footer)
            body_below_callout = "\n".join(hub_path.read_text(encoding="utf-8").split("\n\n---\n## Dev Loop", 1)[0].splitlines()[4:])

            p_rev = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", hub_id, "--stage", "run", "--branch", "feat/x", "--reviewed-sha", "1234abcd", env=env_hub)
            self.assertEqual(p_rev.returncode, 0, p_rev.stdout + p_rev.stderr)
            lines_rev = hub_path.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines_rev[3].startswith("> [!WIP] 已审待发版"), lines_rev[3])
            self.assertIn("status=reviewed", lines_rev[1])

            p_ship = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", hub_id, "--stage", "ship", "--shipped", "v1.0.0", env=env_hub)
            self.assertEqual(p_ship.returncode, 0, p_ship.stdout + p_ship.stderr)
            after_ship = hub_path.read_text(encoding="utf-8")
            lines_ship = after_ship.splitlines()
            self.assertTrue(lines_ship[3].startswith("> [!SUCCESS] 已交付"), lines_ship[3])
            self.assertIn("status=shipped", lines_ship[1])
            body_after_ship = "\n".join(after_ship.split("\n\n---\n## Dev Loop", 1)[0].splitlines()[4:])
            self.assertEqual(body_after_ship, body_below_callout)

    def test_cross_project_slug_disambiguation_and_standalone_symlink_cli_import(self) -> None:
        s1 = "80808080-1111-4111-8111-111111111111"
        s2 = "90909090-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            proj_a = root / "proj-a"
            proj_b = root / "proj-b"
            proj_c = root / "proj-c"
            for d in (proj_a, proj_b, proj_c):
                d.mkdir()

            env1 = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)
            env2 = _clean_env(root, conv_id=s2, root_id=s2, spec_root=spec_root)

            _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(proj_a), "--slug", "same-slug", env=env1)
            _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(proj_b), "--slug", "same-slug", env=env2)

            # In proj-a, slug resolves uniquely to proj-a's spec
            p_a = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", "same-slug", "--cwd", str(proj_a), env=env1)
            self.assertEqual(p_a.returncode, 0, p_a.stdout + p_a.stderr)
            self.assertEqual(json.loads(p_a.stdout)["project"], "proj-a")

            # In unrelated proj-c, slug is ambiguous -> exit 2 + 2 candidates
            p_c = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", "same-slug", "--cwd", str(proj_c), env=env1)
            self.assertEqual(p_c.returncode, 2)
            c_data = json.loads(p_c.stdout)
            self.assertTrue(c_data.get("fix"))
            self.assertEqual(len(c_data.get("candidates", [])), 2)

            # Standalone plugin install + symlink import check for all 3 thin CLIs
            installed = root / "installed-plugin"
            (installed / "scripts").mkdir(parents=True)
            shutil.copy2(SPEC_HUB_SCRIPT, installed / "scripts" / "spec_hub.py")
            for skill_name, src_cli in (("spec-grill", SPEC_GRILL_CLI), ("to-spec", TO_SPEC_CLI), ("debug-fix", DEBUG_FIX_CLI)):
                dst_dir = installed / "skills" / skill_name / "scripts"
                dst_dir.mkdir(parents=True)
                shutil.copy2(src_cli, dst_dir / "spec_cli.py")
                p_direct = _run_py(dst_dir / "spec_cli.py", "list", "--cwd", str(proj_a), env=env1)
                self.assertEqual(p_direct.returncode, 0, p_direct.stdout + p_direct.stderr)

            symlink_cli = root / "sym-spec-cli.py"
            symlink_cli.symlink_to(installed / "skills" / "spec-grill" / "scripts" / "spec_cli.py")
            p_sym = _run_py(symlink_cli, "list", "--cwd", str(proj_a), env=env1)
            self.assertEqual(p_sym.returncode, 0, p_sym.stdout + p_sym.stderr)

    def test_security_hardening_date_traversal_invalid_cwd_detail_record_bom_and_draft_slug(self) -> None:
        s1 = "abababab-1111-4111-8111-111111111111"
        s2 = "cdcdcdcd-2222-4222-8222-222222222222"
        s3 = "efefefef-3333-4333-8333-333333333333"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            repo = root / "sec-repo"
            _init_git_repo(repo)
            env1 = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)
            env2 = _clean_env(root, conv_id=s2, root_id=s2, spec_root=spec_root)

            # 1. --date path traversal rejected with exit 2 and no escape file created
            p_trav = _run_py(
                SPEC_HUB_SCRIPT, "init", "--cwd", str(repo), "--slug", "pwn", "--date", "../../escaped", env=env1
            )
            self.assertEqual(p_trav.returncode, 2)
            self.assertEqual(json.loads(p_trav.stdout).get("code"), "INVALID_DATE")
            self.assertTrue(json.loads(p_trav.stdout).get("fix"))
            self.assertFalse((root / "escaped-pwn").exists())

            # 2. Nonexistent --cwd inside Git repo blocked with INVALID_CWD (cannot bypass IN_REPO_FORBIDDEN)
            p_nocwd = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(repo / "no-such-subdir"),
                "--spec-root",
                str(repo / "specs"),
                "--slug",
                "bypass",
                env=env1,
            )
            self.assertEqual(p_nocwd.returncode, 2)
            self.assertEqual(json.loads(p_nocwd.stdout).get("code"), "INVALID_CWD")
            self.assertTrue(json.loads(p_nocwd.stdout).get("fix"))

            # 3. Empty --slug lands in <YYYY-MM-DD>-draft-<id>/spec.md (D9)
            p_draft = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(repo), "--date", "2026-12-29", env=env1)
            self.assertEqual(p_draft.returncode, 0, p_draft.stdout + p_draft.stderr)
            draft_data = json.loads(p_draft.stdout)
            draft_id = draft_data["spec_id"]
            self.assertEqual(draft_data["slug"], f"draft-{draft_id}")
            self.assertTrue(draft_data["path"].endswith(f"2026-12-29-draft-{draft_id}/spec.md"))

            # 4. Sidecar detail created with .md suffix normalizes cleanly & record on detail is blocked for ALL stages
            p_det = _run_py(SPEC_HUB_SCRIPT, "detail", "--ref", f"{draft_id}/details/api-v2.md", env=env2)
            self.assertEqual(p_det.returncode, 0, p_det.stdout + p_det.stderr)
            det_data = json.loads(p_det.stdout)
            self.assertEqual(det_data["topic"], "api-v2")
            self.assertTrue(det_data["path"].endswith("details/api-v2.md"))
            self.assertFalse(det_data["main_touched"])
            det_before = Path(det_data["path"]).read_bytes()

            for stage in ("rework", "grill", "detail-grill", "fix", "run", "ship", "retro"):
                p_bad_rec = _run_py(
                    SPEC_HUB_SCRIPT, "record", "--ref", f"{draft_id}/details/api-v2", "--stage", stage, env=env2
                )
                self.assertEqual(p_bad_rec.returncode, 2, f"stage={stage}: {p_bad_rec.stdout}")
                err_data = json.loads(p_bad_rec.stdout)
                self.assertEqual(err_data.get("code"), "DETAIL_RECORD_FORBIDDEN")
                self.assertTrue(err_data.get("fix"))
            self.assertEqual(Path(det_data["path"]).read_bytes(), det_before)

            # Finalizing sidecar detail requires replacing template placeholders first
            det_path = Path(det_data["path"])
            d_lines = det_path.read_text(encoding="utf-8").splitlines()
            det_path.write_text(
                "\n".join(d_lines[:4])
                + "\n## 承接主 Spec 边界\n"
                + f"- 主 Spec: {draft_id} ([spec.md](../spec.md))\n"
                + "## 细化场景与行为\n"
                + "- 接口返回 v2 结构并校验必填字段\n",
                encoding="utf-8",
            )
            p_done = _run_py(SPEC_HUB_SCRIPT, "detail-done", "--ref", f"{draft_id}/details/api-v2.md", "--note", "locked", env=env2)
            self.assertEqual(p_done.returncode, 0, p_done.stdout + p_done.stderr)
            self.assertIn("- [api-v2](details/api-v2.md) | status:done", Path(draft_data["path"]).read_text(encoding="utf-8"))

            # 5. Draft v2 spec rejects skipping finalization before recording reviewed SHA
            p_skip = _run_py(
                SPEC_HUB_SCRIPT, "record", "--ref", draft_id, "--stage", "run", "--reviewed-sha", "aabbccdd", env=env1
            )
            self.assertEqual(p_skip.returncode, 2)
            self.assertEqual(json.loads(p_skip.stdout).get("code"), "UNFINALIZED_SPEC")

            # After filling body and finalizing, record --extra-sessions merges upstream checkpoint UUIDs
            d_main = Path(draft_data["path"])
            m_lines = d_main.read_text(encoding="utf-8").splitlines()
            footer_part = d_main.read_text(encoding="utf-8").split("\n\n---\n## Dev Loop", 1)[1]
            d_main.write_text(
                "\n".join(m_lines[:2])
                + "\n# api-v2-spec - 活 Spec\n"
                + m_lines[3]
                + "\n## 背景与痛点\n- 升级协议字段\n## 期望行为与场景\n- 校验通过后落盘\n\n---\n## Agent 执行契约\n- [ ] 单测全绿\n\n---\n## Dev Loop"
                + footer_part,
                encoding="utf-8",
            )
            p_fin = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", draft_id, "--stage", "grill", "--status", "ready", env=env1)
            self.assertEqual(p_fin.returncode, 0, p_fin.stdout + p_fin.stderr)

            p_extra = _run_py(
                SPEC_HUB_SCRIPT,
                "record",
                "--ref",
                draft_id,
                "--stage",
                "run",
                "--reviewed-sha",
                "aabbccdd",
                "--extra-sessions",
                s3,
                env=env1,
            )
            self.assertEqual(p_extra.returncode, 0, p_extra.stdout + p_extra.stderr)
            self.assertIn(s3, json.loads(p_extra.stdout)["source_sessions"])

            # 6. init --template to-spec --status ready is blocked until content is filled and preflight passes
            p_ts_block = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(repo),
                "--slug",
                "to-spec-plan",
                "--template",
                "to-spec",
                "--status",
                "ready",
                "--source-sessions",
                s3,
                env=env1,
            )
            self.assertEqual(p_ts_block.returncode, 2)
            self.assertEqual(json.loads(p_ts_block.stdout).get("code"), "READY_REQUIRES_PREFLIGHT")

            p_ts = _run_py(
                SPEC_HUB_SCRIPT,
                "init",
                "--cwd",
                str(repo),
                "--slug",
                "to-spec-plan",
                "--template",
                "to-spec",
                "--source-sessions",
                s3,
                env=env1,
            )
            self.assertEqual(p_ts.returncode, 0, p_ts.stdout + p_ts.stderr)
            ts_data = json.loads(p_ts.stdout)
            self.assertIn(s3, ts_data["source_sessions"])
            ts_path = Path(ts_data["path"])
            ts_lines = ts_path.read_text(encoding="utf-8").splitlines()
            ts_path.write_text(
                "\n".join(ts_lines[:4])
                + "\n## 1. 目标与范围\n- 落地重构契约\n## 2. 用户豁免项\n- 无\n"
                + "## 3. 已锁定约束与参考规范\n- 纯标准库实现\n"
                + "## 4. 输入资料与预期产出\n- scripts/demo.py\n"
                + "## 5. 验收与独立审校标准\n- unittest 全绿\n## 6. 待确认项与风险\n- 无\n",
                encoding="utf-8",
            )
            p_ts_ready = _run_py(
                SPEC_HUB_SCRIPT, "record", "--ref", ts_data["spec_id"], "--stage", "grill", "--status", "ready", env=env1
            )
            self.assertEqual(p_ts_ready.returncode, 0, p_ts_ready.stdout + p_ts_ready.stderr)
            self.assertIn("> [!DONE]", ts_path.read_text(encoding="utf-8"))

            # 7. UTF-8 BOM file does not lose sessions or duplicate agy-source-sessions on record
            bom_spec = root / "bom-spec.md"
            bom_spec.write_text(f"\ufeff<!-- agy-source-sessions: {s1} -->\n# BOM Spec\nBody\n", encoding="utf-8")
            p_bom = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", str(bom_spec), "--stage", "run", "--note", "ok", env=env2)
            self.assertEqual(p_bom.returncode, 0, p_bom.stdout + p_bom.stderr)
            bom_after = bom_spec.read_text(encoding="utf-8")
            self.assertEqual(bom_after.count("agy-source-sessions:"), 1)
            self.assertIn(s1, bom_after.splitlines()[0])
            self.assertIn(s2, bom_after.splitlines()[0])

            # 8. init --link against custom file without 8-char ID fails BEFORE creating orphan spec
            no_id_file = root / "plain.md"
            no_id_file.write_text("# Plain Note\n", encoding="utf-8")
            p_bad_link = _run_py(
                SPEC_HUB_SCRIPT, "init", "--cwd", str(repo), "--slug", "no-orphan", "--link", str(no_id_file), env=env1
            )
            self.assertEqual(p_bad_link.returncode, 2)
            self.assertEqual(json.loads(p_bad_link.stdout).get("code"), "INVALID_LINK_TARGET_ID")
            self.assertFalse(list((spec_root / "sec-repo").glob("*-no-orphan")))

    def test_grill_template_ssot_detail_skeleton_and_todo_scanning(self) -> None:
        s1 = "f0f0f0f0-1111-4111-8111-111111111111"
        tpl_path = REPO_ROOT / "skills" / "spec-grill" / "assets" / "spec-template.md"
        tpl_body = "\n".join(tpl_path.read_text(encoding="utf-8").splitlines()[2:]) + "\n"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            work_dir = root / "demo-todo"
            work_dir.mkdir()
            env = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)

            # 1. init default grill body matches assets/spec-template.md byte-for-byte (with title substituted)
            p_init = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(work_dir), "--slug", "todo-check", env=env)
            self.assertEqual(p_init.returncode, 0, p_init.stdout + p_init.stderr)
            created = json.loads(p_init.stdout)
            spec_id = created["spec_id"]
            spec_path = Path(created["path"])
            spec_body = "\n".join(spec_path.read_text(encoding="utf-8").splitlines()[2:]) + "\n"
            self.assertEqual(spec_body, tpl_body.replace("<待命名>", "todo-check", 1))

            # 2. Standalone copy of spec_hub.py (without assets/spec-template.md) falls back identically
            standalone_dir = root / "standalone"
            standalone_dir.mkdir()
            standalone_script = standalone_dir / "spec_hub.py"
            shutil.copy2(SPEC_HUB_SCRIPT, standalone_script)
            p_fb = _run_py(standalone_script, "init", "--cwd", str(work_dir), "--slug", "fallback-check", env=env)
            self.assertEqual(p_fb.returncode, 0, p_fb.stdout + p_fb.stderr)
            fb_path = Path(json.loads(p_fb.stdout)["path"])
            fb_body = "\n".join(fb_path.read_text(encoding="utf-8").splitlines()[2:]) + "\n"
            self.assertEqual(fb_body, tpl_body.replace("<待命名>", "fallback-check", 1))

            # 3. Detail template drops 待决项 and adopts the 3-section skeleton
            p_det = _run_py(SPEC_HUB_SCRIPT, "detail", "--main", spec_id, "--topic", "edge-flow", env=env)
            self.assertEqual(p_det.returncode, 0, p_det.stdout + p_det.stderr)
            det_path = Path(json.loads(p_det.stdout)["path"])
            det_text = det_path.read_text(encoding="utf-8")
            self.assertNotIn("待决项", det_text)
            for heading in ("## 承接主 Spec 边界", "## 细化场景与行为", "## 约束与验收 (选填)"):
                self.assertIn(heading, det_text)

            # Baseline has zero unresolved TODOs (top > [!TODO] callout must not false-positive)
            p_base = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", spec_id, env=env)
            self.assertEqual(p_base.returncode, 0, p_base.stdout + p_base.stderr)
            self.assertEqual(json.loads(p_base.stdout)["unresolved_todos"], 0)

            # 4. Positive + negative TODO scanning cases across main Spec and detail page
            human_part, sep, footer_part = spec_path.read_text(encoding="utf-8").partition("\n\n---\n")
            todo_sample = (
                "\n"
                "- TODO: 补充错误降级策略\n"
                "  * TODO: 写明并发上限\n"
                "1. TODO: 补充步骤一\n"
                "- 普通列表里提到 TODO: 不在行首\n"
                "- todo: 小写不计入\n"
                "TODO: 顶格正文不算列表项\n"
                "正文段落里顺带提到 TODO: 不误报\n"
                "```markdown\n"
                "- TODO: backtick fence ignored\n"
                "1. TODO: backtick ordered ignored\n"
                "```\n"
                "~~~\n"
                "* TODO: tilde fence ignored\n"
                "~~~\n"
            )
            spec_path.write_text(human_part + todo_sample + sep + footer_part, encoding="utf-8")
            det_path.write_text(det_text + "  2. TODO:补充附页异常分支\n", encoding="utf-8")

            p_res = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", spec_id, env=env)
            self.assertEqual(p_res.returncode, 0, p_res.stdout + p_res.stderr)
            res_data = json.loads(p_res.stdout)
            self.assertEqual(res_data["unresolved_todos"], 4)
            self.assertEqual(res_data["details"][0]["unresolved_todos"], 1)
            self.assertTrue(any("4 unresolved TODO: item(s)" in w for w in res_data["warnings"]), res_data["warnings"])

            # Direct detail resolve reports 1 TODO + warning
            p_res_det = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", f"{spec_id}/details/edge-flow", env=env)
            self.assertEqual(p_res_det.returncode, 0, p_res_det.stdout + p_res_det.stderr)
            det_data = json.loads(p_res_det.stdout)
            self.assertEqual(det_data["unresolved_todos"], 1)
            self.assertTrue(any("1 unresolved TODO: item(s)" in w for w in det_data["warnings"]), det_data["warnings"])

            # list surfaces unresolved_todos
            p_list = _run_py(SPEC_HUB_SCRIPT, "list", "--cwd", str(work_dir), env=env)
            self.assertEqual(p_list.returncode, 0, p_list.stdout + p_list.stderr)
            listed = {item["spec_id"]: item for item in json.loads(p_list.stdout)["specs"]}
            self.assertEqual(listed[spec_id]["unresolved_todos"], 4)

            # Cleaning all real list-leading TODOs clears count & warning
            spec_path.write_text(human_part + "\n- 普通列表里提到 TODO: 不在行首\n" + sep + footer_part, encoding="utf-8")
            det_path.write_text(det_text, encoding="utf-8")
            p_clean = _run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", spec_id, env=env)
            self.assertEqual(p_clean.returncode, 0, p_clean.stdout + p_clean.stderr)
            clean_data = json.loads(p_clean.stdout)
            self.assertEqual(clean_data["unresolved_todos"], 0)
            self.assertFalse(any("TODO:" in w for w in clean_data["warnings"]), clean_data["warnings"])


    def test_v2_preflight_five_gates_snippet_degradation_and_stale_review_invalidation(self) -> None:
        s1 = "f1f1f1f1-1111-4111-8111-111111111111"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_root = root / "specs"
            ext_repo = root / "ext-app"
            ext_repo.mkdir()
            (ext_repo / "AGENTS.md").write_text("# External Repo Guide\n", encoding="utf-8")
            (ext_repo / "consumer.py").write_text("LEGACY_TOKEN = 'old_marker_v1'\n", encoding="utf-8")
            env = _clean_env(root, conv_id=s1, root_id=s1, spec_root=spec_root)

            # 1. check-snippet: agy-dev repo blocks banned/style words; external repo degrades gracefully
            bad_snip = "旧版方案不能直接覆盖，已经存在红线。"
            p_agy = _run_py(SPEC_HUB_SCRIPT, "check-snippet", "--cwd", str(REPO_ROOT), "--text", bad_snip, env=env)
            self.assertEqual(p_agy.returncode, 2)
            agy_data = json.loads(p_agy.stdout)
            self.assertEqual(agy_data["mode"], "agy_dev_repo_rules")
            self.assertTrue(agy_data["violations"])

            p_ext = _run_py(SPEC_HUB_SCRIPT, "check-snippet", "--cwd", str(ext_repo), "--text", bad_snip, env=env)
            self.assertEqual(p_ext.returncode, 0, p_ext.stdout + p_ext.stderr)
            ext_data = json.loads(p_ext.stdout)
            self.assertEqual(ext_data["mode"], "external_repo_advisory")
            self.assertIn("AGENTS.md", ext_data["detected_rule_docs"])

            # 2. Living Spec with source path leak + fullwidth punct + placeholder fails preflight without mutating file
            p_init = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(ext_repo), "--slug", "gate-demo", env=env)
            spec_id = json.loads(p_init.stdout)["spec_id"]
            spec_path = Path(json.loads(p_init.stdout)["path"])
            before_bytes = spec_path.read_bytes()
            p_fail_ready = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", spec_id, "--stage", "grill", "--status", "ready", env=env)
            self.assertEqual(p_fail_ready.returncode, 2)
            self.assertEqual(json.loads(p_fail_ready.stdout).get("code"), "FINALIZE_PREFLIGHT_FAILED")
            # Original file and draft status strictly preserved on failure
            self.assertEqual(spec_path.read_bytes(), before_bytes)

            # Inject source leak and fullwidth punctuation in human co-editing section
            h_lines = spec_path.read_text(encoding="utf-8").splitlines()
            spec_path.write_text(
                "\n".join(h_lines[:4])
                + "\n## 背景与痛点\n- 直接改 scripts/demo.py，导致耦合。\n"
                + "## 期望行为与场景\n- 修复逻辑\n\n---\n## Agent 执行契约\n- [ ] 单测通过\n",
                encoding="utf-8",
            )
            p_hygiene = _run_py(SPEC_HUB_SCRIPT, "preflight", "--ref", spec_id, "--cwd", str(ext_repo), env=env)
            self.assertEqual(p_hygiene.returncode, 2)
            hy_codes = {b["code"] for b in json.loads(p_hygiene.stdout)["blockers"]}
            self.assertIn("SOURCE_PATH_LEAK", hy_codes)
            self.assertIn("SPEC_FULLWIDTH_PUNCT", hy_codes)

            # 3. Clean Spec + probe with >=3 core files, external_limit unverified, and cold review timeout -> blocked
            spec_path.write_text(
                "\n".join(h_lines[:4])
                + "\n## 背景与痛点\n- 下游调用方需要统一协议\n"
                + "## 期望行为与场景\n- 迁移旧标记并保持平滑兼容\n\n---\n## Agent 执行契约\n- [ ] 全量单测通过\n",
                encoding="utf-8",
            )
            probe_bad = {
                "candidate_files": ["a.py", "b.py", "c.py"],
                "symbols_or_markers": ["old_marker_v1"],
                "hard_limits": [
                    {"name": "platform_cap", "value": "500", "kind": "external_limit", "source": ""},
                    {"name": "body_budget", "value": "4200", "kind": "project_budget"},
                ],
            }
            p_probe_bad = _run_py(
                SPEC_HUB_SCRIPT,
                "preflight",
                "--ref",
                spec_id,
                "--cwd",
                str(ext_repo),
                "--probe-json",
                json.dumps(probe_bad),
                "--require-cold-review",
                "--cold-review-status",
                "timeout",
                env=env,
            )
            self.assertEqual(p_probe_bad.returncode, 2)
            pb_data = json.loads(p_probe_bad.stdout)
            pb_codes = {b["code"] for b in pb_data["blockers"]}
            self.assertIn("UNVERIFIED_EXTERNAL_LIMIT", pb_codes)
            self.assertIn("COLD_REVIEW_INCOMPLETE", pb_codes)
            self.assertTrue(pb_data["needs_cold_review"])
            self.assertIn("consumer.py", pb_data["downstream_scan"]["unlisted_downstream_files"])

            # 4. Fix probe source & pass cold review -> finalize -> review -> retro keeps valid -> edit invalidates review
            probe_bad["hard_limits"][0]["source"] = "docs verified across all sibling variants"
            probe_bad["hard_limits"][0]["variants_checked"] = True
            p_probe_ok = _run_py(
                SPEC_HUB_SCRIPT,
                "preflight",
                "--ref",
                spec_id,
                "--cwd",
                str(ext_repo),
                "--probe-json",
                json.dumps(probe_bad),
                "--require-cold-review",
                "--cold-review-status",
                "pass",
                env=env,
            )
            self.assertEqual(p_probe_ok.returncode, 0, p_probe_ok.stdout + p_probe_ok.stderr)

            p_ready = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", spec_id, "--stage", "grill", "--status", "ready", env=env)
            self.assertEqual(p_ready.returncode, 0, p_ready.stdout + p_ready.stderr)
            p_rev = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", spec_id, "--stage", "run", "--reviewed-sha", "cafebabe", env=env)
            self.assertEqual(p_rev.returncode, 0, p_rev.stdout + p_rev.stderr)

            # Appending retro log must NOT invalidate review
            p_retro = _run_py(SPEC_HUB_SCRIPT, "record", "--ref", spec_id, "--stage", "retro", "--note", "clean", env=env)
            self.assertEqual(p_retro.returncode, 0, p_retro.stdout + p_retro.stderr)
            info_after_retro = json.loads(_run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", spec_id, env=env).stdout)
            self.assertFalse(info_after_retro["review_stale"])
            self.assertEqual(info_after_retro["reviewed_sha"], "cafebabe")

            # Editing execution contract DOES invalidate review
            cur = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(cur.replace("全量单测通过", "全量单测与压测通过"), encoding="utf-8")
            info_stale = json.loads(_run_py(SPEC_HUB_SCRIPT, "resolve", "--ref", spec_id, env=env).stdout)
            self.assertTrue(info_stale["review_stale"])
            self.assertEqual(info_stale["reviewed_sha"], "")
            self.assertEqual(info_stale["stale_reviewed_sha"], "cafebabe")

            # 5. Non-run stage (--stage fix --reviewed-sha) and bare --status reviewed MUST NOT bypass v2 finalization guard
            p_draft2 = _run_py(SPEC_HUB_SCRIPT, "init", "--cwd", str(ext_repo), "--slug", "fix-guard", env=env)
            d2_id = json.loads(p_draft2.stdout)["spec_id"]
            p_fix_bypass = _run_py(
                SPEC_HUB_SCRIPT,
                "record",
                "--ref",
                d2_id,
                "--stage",
                "fix",
                "--reviewed-sha",
                "abcdef12",
                "--status",
                "reviewed",
                env=env,
            )
            self.assertEqual(p_fix_bypass.returncode, 2)
            self.assertEqual(json.loads(p_fix_bypass.stdout).get("code"), "UNFINALIZED_SPEC")

            p_status_bypass = _run_py(
                SPEC_HUB_SCRIPT, "record", "--ref", d2_id, "--stage", "run", "--status", "reviewed", env=env
            )
            self.assertEqual(p_status_bypass.returncode, 2)
            self.assertEqual(json.loads(p_status_bypass.stdout).get("code"), "UNFINALIZED_SPEC")

            # 6. Invalid --probe-json returns structured exit 2 with fix (no traceback)
            p_bad_json = _run_py(
                SPEC_HUB_SCRIPT, "preflight", "--ref", d2_id, "--probe-json", "{bad json", env=env
            )
            self.assertEqual(p_bad_json.returncode, 2)
            bad_j = json.loads(p_bad_json.stdout)
            self.assertEqual(bad_j.get("code"), "INVALID_PROBE_JSON")
            self.assertTrue(bad_j.get("fix"))


if __name__ == "__main__":
    unittest.main()
