#!/usr/bin/env python3
"""Unit tests for skills/swarm-run/scripts/resolve_spec.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOLVE_SCRIPT = REPO_ROOT / "skills" / "swarm-run" / "scripts" / "resolve_spec.py"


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


class ResolveSpecTests(unittest.TestCase):
    def test_resolves_short_code_slug_checkpoint_uuid_and_abs_path(self) -> None:
        conv_id = "277041d6-63ff-4ad6-81cb-dd94ad2c03fa"
        upstream_id = "11111111-1111-4111-8111-111111111111"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            cdir = brain / conv_id
            (cdir / "scratch").mkdir(parents=True)
            spec_path = cdir / "spec.md"
            spec_path.write_text(
                f"<!-- agy-source-sessions: {upstream_id}, {conv_id}, {upstream_id} -->\n# Spec\n",
                encoding="utf-8",
            )
            slug_path = cdir / "api-v2-spec.md"
            slug_path.write_text(f"<!-- agy-source-sessions: {conv_id} -->\n# API Spec\n", encoding="utf-8")
            ckpt_path = cdir / "scratch" / "checkpoint.md"
            ckpt_path.write_text(f"<!-- agy-source-sessions: {upstream_id},{conv_id} -->\n# Checkpoint\n", encoding="utf-8")

            # 8-char short code -> default spec.md
            p1 = _run_py(RESOLVE_SCRIPT, "--ref", "277041d6", "--brain-root", str(brain))
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            d1 = json.loads(p1.stdout)
            self.assertEqual(Path(d1["path"]), spec_path.resolve())
            self.assertEqual(d1["conversation_id"], conv_id)
            self.assertEqual(d1["source_sessions"], [upstream_id, conv_id])

            # <short>/<slug> -> <slug>-spec.md
            p2 = _run_py(RESOLVE_SCRIPT, "--ref", "Spec: 277041d6/api-v2", "--brain-root", str(brain))
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            d2 = json.loads(p2.stdout)
            self.assertEqual(Path(d2["path"]), slug_path.resolve())
            self.assertEqual(d2["source_sessions"], [conv_id])

            # <short>/checkpoint -> scratch/checkpoint.md
            p3 = _run_py(RESOLVE_SCRIPT, "--ref", "277041d6/checkpoint", "--brain-root", str(brain))
            self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
            d3 = json.loads(p3.stdout)
            self.assertEqual(Path(d3["path"]), ckpt_path.resolve())
            self.assertEqual(d3["source_sessions"], [upstream_id, conv_id])

            # Full UUID -> default spec.md
            p4 = _run_py(RESOLVE_SCRIPT, "--ref", conv_id, "--brain-root", str(brain))
            self.assertEqual(p4.returncode, 0, p4.stdout + p4.stderr)
            self.assertEqual(Path(json.loads(p4.stdout)["path"]), spec_path.resolve())

            # Absolute path -> direct resolution
            p5 = _run_py(RESOLVE_SCRIPT, "--ref", str(spec_path))
            self.assertEqual(p5.returncode, 0, p5.stdout + p5.stderr)
            d5 = json.loads(p5.stdout)
            self.assertEqual(Path(d5["path"]), spec_path.resolve())
            self.assertEqual(d5["conversation_id"], conv_id)
            self.assertEqual(d5["source_sessions"], [upstream_id, conv_id])

    def test_discovers_across_multi_profile_home(self) -> None:
        conv_id = "abcdef12-3456-4789-8abc-def123456789"
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            prof_brain = fake_home / ".agy-profiles" / "3" / ".gemini" / "antigravity-cli" / "brain"
            spec_path = prof_brain / conv_id / "spec.md"
            spec_path.parent.mkdir(parents=True)
            spec_path.write_text(f"<!-- agy-source-sessions: {conv_id} -->\n# Multi-profile Spec\n", encoding="utf-8")

            env = {**os.environ, "HOME": str(fake_home)}
            env.pop("ANTIGRAVITY_BRAIN_ROOT", None)
            proc = _run_py(RESOLVE_SCRIPT, "--ref", "abcdef12", env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(Path(data["path"]), spec_path.resolve())
            self.assertEqual(data["conversation_id"], conv_id)

    def test_returns_exit_2_with_fix_and_candidates_on_missing_collision_and_multi_slug(self) -> None:
        coll_a = "deadbeef-1111-4111-8111-111111111111"
        coll_b = "deadbeef-2222-4222-8222-222222222222"
        multi_id = "cafebabe-1111-4111-8111-111111111111"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            for cid in (coll_a, coll_b):
                (brain / cid).mkdir(parents=True)
                (brain / cid / "spec.md").write_text("# Spec\n", encoding="utf-8")

            (brain / multi_id).mkdir(parents=True)
            (brain / multi_id / "alpha-spec.md").write_text("# Alpha\n", encoding="utf-8")
            (brain / multi_id / "beta-spec.md").write_text("# Beta\n", encoding="utf-8")

            # Missing --ref
            p_empty = _run_py(RESOLVE_SCRIPT, "--brain-root", str(brain))
            self.assertEqual(p_empty.returncode, 2)
            self.assertTrue(json.loads(p_empty.stdout).get("fix"))

            # Nonexistent short code
            p_missing = _run_py(RESOLVE_SCRIPT, "--ref", "00000000", "--brain-root", str(brain))
            self.assertEqual(p_missing.returncode, 2)
            d_missing = json.loads(p_missing.stdout)
            self.assertTrue(d_missing.get("fix"))
            self.assertEqual(d_missing.get("candidates"), [])

            # Invalid short code (< 8 chars)
            p_short = _run_py(RESOLVE_SCRIPT, "--ref", "deadbee", "--brain-root", str(brain))
            self.assertEqual(p_short.returncode, 2)
            self.assertTrue(json.loads(p_short.stdout).get("fix"))

            # Short code collision across two sessions
            p_coll = _run_py(RESOLVE_SCRIPT, "--ref", "deadbeef", "--brain-root", str(brain))
            self.assertEqual(p_coll.returncode, 2)
            d_coll = json.loads(p_coll.stdout)
            self.assertTrue(d_coll.get("fix"))
            cand_ids = [c["conversation_id"] for c in d_coll.get("candidates", [])]
            self.assertEqual(cand_ids, [coll_a, coll_b])

            # Longer prefix resolves collision cleanly
            p_disambig = _run_py(RESOLVE_SCRIPT, "--ref", "deadbeef-2222", "--brain-root", str(brain))
            self.assertEqual(p_disambig.returncode, 0, p_disambig.stdout + p_disambig.stderr)
            self.assertEqual(json.loads(p_disambig.stdout)["conversation_id"], coll_b)

            # Multiple <slug>-spec.md without spec.md and without slug -> exit 2 + candidates
            p_multi = _run_py(RESOLVE_SCRIPT, "--ref", "cafebabe", "--brain-root", str(brain))
            self.assertEqual(p_multi.returncode, 2)
            d_multi = json.loads(p_multi.stdout)
            self.assertTrue(d_multi.get("fix"))
            refs = [c["ref"] for c in d_multi.get("candidates", [])]
            self.assertEqual(refs, ["cafebabe/alpha", "cafebabe/beta"])

            # Nonexistent slug returns available candidates
            p_bad_slug = _run_py(RESOLVE_SCRIPT, "--ref", "cafebabe/gamma", "--brain-root", str(brain))
            self.assertEqual(p_bad_slug.returncode, 2)
            d_bad_slug = json.loads(p_bad_slug.stdout)
            self.assertEqual([c["ref"] for c in d_bad_slug.get("candidates", [])], ["cafebabe/alpha", "cafebabe/beta"])

    def test_checkpoint_only_session_lists_checkpoint_candidate_on_bare_short_code(self) -> None:
        ckpt_only_id = "fedcba98-1111-4111-8111-111111111111"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            ckpt_path = brain / ckpt_only_id / "scratch" / "checkpoint.md"
            ckpt_path.parent.mkdir(parents=True)
            ckpt_path.write_text(f"<!-- agy-source-sessions: {ckpt_only_id} -->\n# Checkpoint Only\n", encoding="utf-8")

            p_bare = _run_py(RESOLVE_SCRIPT, "--ref", "fedcba98", "--brain-root", str(brain))
            self.assertEqual(p_bare.returncode, 2)
            d_bare = json.loads(p_bare.stdout)
            self.assertTrue(d_bare.get("fix"))
            self.assertEqual([c["ref"] for c in d_bare.get("candidates", [])], ["fedcba98/checkpoint"])
            self.assertEqual(Path(d_bare["candidates"][0]["path"]), ckpt_path.resolve())

            p_explicit = _run_py(RESOLVE_SCRIPT, "--ref", "fedcba98/checkpoint", "--brain-root", str(brain))
            self.assertEqual(p_explicit.returncode, 0, p_explicit.stdout + p_explicit.stderr)
            self.assertEqual(Path(json.loads(p_explicit.stdout)["path"]), ckpt_path.resolve())

    def test_hub_resolution_multi_profile_record_and_warnings(self) -> None:
        conv_main = "12121212-1111-4111-8111-111111111111"
        conv_sub = "34343434-2222-4222-8222-222222222222"
        spec_hub_script = REPO_ROOT / "scripts" / "spec_hub.py"
        with tempfile.TemporaryDirectory() as td:
            real_home = Path(td)
            prof3_home = real_home / ".agy-profiles" / "3"
            prof3_home.mkdir(parents=True)
            work_dir = real_home / "hub-proj"
            work_dir.mkdir()
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("AGY_SPEC_ROOT", "ANTIGRAVITY_BRAIN_ROOT", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")
            }
            env["HOME"] = str(prof3_home)
            env["ANTIGRAVITY_CONVERSATION_ID"] = conv_main
            env["ANTIGRAVITY_ROOT_CONVERSATION_ID"] = conv_main

            p_init = _run_py(spec_hub_script, "init", "--cwd", str(work_dir), "--slug", "search-v2", env=env)
            self.assertEqual(p_init.returncode, 0, p_init.stdout + p_init.stderr)
            spec_id = json.loads(p_init.stdout)["spec_id"]
            spec_path = Path(json.loads(p_init.stdout)["path"])

            # Add unresolved question, TODO item & draft detail
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8") + "\n> [!QUESTION] Confirm index strategy?\n- TODO: Clarify timeout\n",
                encoding="utf-8",
            )
            _run_py(spec_hub_script, "detail", "--main", spec_id, "--topic", "ranking", env=env)

            # Resolve by slug returns warnings and details
            p_res = _run_py(RESOLVE_SCRIPT, "--ref", "search-v2", "--cwd", str(work_dir), env=env)
            self.assertEqual(p_res.returncode, 0, p_res.stdout + p_res.stderr)
            data = json.loads(p_res.stdout)
            self.assertEqual(data["spec_id"], spec_id)
            self.assertEqual(data["unresolved_questions"], 1)
            self.assertEqual(data["unresolved_todos"], 1)
            self.assertEqual(len(data["draft_details"]), 1)
            self.assertEqual(len(data["warnings"]), 3)

            # Draft v2 spec rejects skipping finalization before recording reviewed SHA
            p_skip = _run_py(
                RESOLVE_SCRIPT,
                "--ref",
                spec_id,
                "--record",
                "--stage",
                "run",
                "--branch",
                "feat/search-v2",
                "--reviewed-sha",
                "deadbeef",
                "--cwd",
                str(work_dir),
                env=env,
            )
            self.assertEqual(p_skip.returncode, 2)
            self.assertEqual(json.loads(p_skip.stdout).get("code"), "UNFINALIZED_SPEC")

            # Clean detail & main spec, finalize both, then record run handoff cleanly
            det_path = spec_path.parent / "details" / "ranking.md"
            d_lines = det_path.read_text(encoding="utf-8").splitlines()
            det_path.write_text(
                "\n".join(d_lines[:4])
                + "\n## 承接主 Spec 边界\n"
                + f"- 主 Spec: {spec_id} ([spec.md](../spec.md))\n"
                + "## 细化场景与行为\n- 排序权重按相关性降序\n",
                encoding="utf-8",
            )
            p_dd = _run_py(spec_hub_script, "detail-done", "--ref", f"{spec_id}/details/ranking", env=env)
            self.assertEqual(p_dd.returncode, 0, p_dd.stdout + p_dd.stderr)

            m_text = spec_path.read_text(encoding="utf-8")
            m_lines = m_text.splitlines()
            footer = m_text.split("\n\n---\n## Dev Loop", 1)[1]
            spec_path.write_text(
                "\n".join(m_lines[:4])
                + "\n## 背景与痛点\n- 检索召回率不足\n## 期望行为与场景\n- 启用新版索引策略并设 5s 超时\n"
                + "\n---\n## Agent 执行契约\n- [ ] 排序单测通过\n\n---\n## Dev Loop"
                + footer,
                encoding="utf-8",
            )
            p_ready = _run_py(spec_hub_script, "record", "--ref", spec_id, "--stage", "grill", "--status", "ready", env=env)
            self.assertEqual(p_ready.returncode, 0, p_ready.stdout + p_ready.stderr)

            # Record run handoff via resolve_spec.py --record
            p_rec = _run_py(
                RESOLVE_SCRIPT,
                "--ref",
                spec_id,
                "--record",
                "--stage",
                "run",
                "--branch",
                "feat/search-v2",
                "--reviewed-sha",
                "deadbeef",
                "--deferred",
                "P2-9: defer icon tweak",
                "--note",
                "tests green",
                "--cwd",
                str(work_dir),
                env=env,
            )
            self.assertEqual(p_rec.returncode, 0, p_rec.stdout + p_rec.stderr)
            self.assertEqual(json.loads(p_rec.stdout)["reviewed_sha"], "deadbeef")

            # Subagent cannot --record
            sub_env = {**env, "ANTIGRAVITY_CONVERSATION_ID": conv_sub, "ANTIGRAVITY_ROOT_CONVERSATION_ID": conv_main}
            p_sub = _run_py(RESOLVE_SCRIPT, "--ref", spec_id, "--record", "--stage", "run", env=sub_env)
            self.assertEqual(p_sub.returncode, 2)
            self.assertEqual(json.loads(p_sub.stdout).get("code"), "SUBAGENT_WRITE_FORBIDDEN")


if __name__ == "__main__":
    unittest.main()
