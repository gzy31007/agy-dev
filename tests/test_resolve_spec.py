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


if __name__ == "__main__":
    unittest.main()
