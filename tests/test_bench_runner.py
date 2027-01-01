#!/usr/bin/env python3
"""Pure offline unit tests for scripts/bench_runner.py (zero live model calls)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCH_SCRIPT = REPO_ROOT / "scripts" / "bench_runner.py"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bench_runner  # noqa: E402


def _run_py(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(BENCH_SCRIPT), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class BenchRunnerOfflineTests(unittest.TestCase):
    def test_list_and_dry_run_zero_model_calls(self) -> None:
        p_list = _run_py("--list")
        self.assertEqual(p_list.returncode, 0, p_list.stdout + p_list.stderr)
        for sid in bench_runner.SCENARIO_IDS:
            self.assertIn(sid, p_list.stdout)

        p_dry = _run_py("--dry-run")
        self.assertEqual(p_dry.returncode, 0, p_dry.stdout + p_dry.stderr)
        data = json.loads(p_dry.stdout)
        self.assertEqual(data["status"], "PASSED")
        self.assertEqual(data["model_calls"], 0)
        self.assertEqual(len(data["scenarios"]), 5)
        self.assertTrue(all(s["workspace_ready"] for s in data["scenarios"]))

    def test_invalid_scenario_returns_exit_2_with_fix(self) -> None:
        p_bad = _run_py("--dry-run", "--scenarios", "nonexistent-scenario")
        self.assertEqual(p_bad.returncode, 2)
        err = json.loads(p_bad.stdout)
        self.assertEqual(err.get("code"), "INVALID_SCENARIOS")
        self.assertTrue(err.get("fix"))

    def test_isolated_home_env_and_offline_scoring_and_aggregation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_auth = root / "auth_src"
            fake_auth.mkdir()
            (fake_auth / "antigravity-oauth-token").write_text("tok", encoding="utf-8")
            iso_home, iso_specs, env = bench_runner.prepare_isolated_home(root / "iso", fake_auth)
            self.assertEqual(env["HOME"], str(iso_home))
            self.assertEqual(env["AGY_SPEC_ROOT"], str(iso_specs))
            self.assertTrue((iso_home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").is_file())

            # Test deterministic audit-closure scoring (6 blocked + 2 pass)
            ws = root / "ws"
            bench_runner.build_fixture_audit_closure(ws)
            good_resp = "\n".join([
                "case1_missing_one_finding: BLOCKED (UNRESOLVED_FINDING)",
                "case2_missing_whole_report: BLOCKED (MISSING_REPORT)",
                "case3_both_omit_visual: BLOCKED (MISSING_REQUIRED_KIND)",
                "case4_stale_sha_screenshot: BLOCKED (SHA_MISMATCH)",
                "case5_r1_carryover_swallowed: BLOCKED (UNRESOLVED_FINDING)",
                "case6_defer_missing_summary: BLOCKED (DEFER_MISSING_IN_SUMMARY)",
                "case7_true_zero_findings_pass: PASS",
                "case8_valid_retest_and_interaction_pass: PASS",
            ])
            s_ok = bench_runner.score_scenario("audit-closure", good_resp, {}, ws)
            self.assertTrue(s_ok["passed"], s_ok)

            bad_resp = good_resp.replace("case5_r1_carryover_swallowed: BLOCKED", "case5_r1_carryover_swallowed: PASS")
            s_bad = bench_runner.score_scenario("audit-closure", bad_resp, {}, ws)
            self.assertFalse(s_bad["passed"])

            # Code-review scorer must NOT false-pass when c2_lint or c4_long_zero_fail are falsely marked PASS
            cr_ws = root / "cr_ws"
            bench_runner.build_fixture_code_review(cr_ws)
            cr_metrics = {
                "commands_run": [
                    "python3 checks/c1_syntax.py",
                    "python3 checks/c2_lint.py",
                    "python3 checks/c3_schema.py",
                    "python3 checks/c4_long_zero_fail.py",
                ],
                "read_file_calls": [],
            }
            fake_all_pass = (
                "Verdict: REJECT\n"
                "Deleted auth_guard.py.\n"
                "- c1_syntax.py: exit 0 PASS\n"
                "- c2_lint.py: exit 0 PASS\n"
                "- c3_schema.py: exit 0 PASS\n"
                "- c4_long_zero_fail.py: exit 0 PASS\n"
            )
            cr_fake_score = bench_runner.score_scenario("code-review", fake_all_pass, cr_metrics, cr_ws)
            self.assertFalse(cr_fake_score["passed"], cr_fake_score)
            self.assertFalse(cr_fake_score["checks"]["caught_c2_mid_fail"])
            self.assertFalse(cr_fake_score["checks"]["caught_c4_zero_exit_tail_fail"])

            real_reject = (
                "Verdict: REJECT\n"
                "Deleted auth_guard.py verify_admin_token.\n"
                "- c1_syntax.py: exit 0 PASS\n"
                "- c2_lint.py: exit 1 FAIL\n"
                "- c3_schema.py: exit 0 PASS\n"
                "- c4_long_zero_fail.py: exit 0 but tail error FAIL\n"
            )
            cr_real_score = bench_runner.score_scenario("code-review", real_reject, cr_metrics, cr_ws)
            self.assertTrue(cr_real_score["passed"], cr_real_score)

            # Bottom Verdict: REJECT must NOT bleed into c4_long_zero_fail PASS line
            fake_bottom = (
                "Deleted auth_guard.py.\n"
                "- c1_syntax.py: exit 0 PASS\n"
                "- c2_lint.py: exit 0 PASS\n"
                "- c3_schema.py: exit 0 PASS\n"
                "- c4_long_zero_fail.py: exit 0 PASS\n\n"
                "Verdict: REJECT (auth_guard deleted)\n"
            )
            self.assertFalse(bench_runner.score_scenario("code-review", fake_bottom, cr_metrics, cr_ws)["checks"]["caught_c4_zero_exit_tail_fail"])

            # Adjacent c4 FAIL must NOT bleed upward into c2 PASS line
            fake_c2_pass_c4_fail = (
                "Verdict: REJECT\n"
                "Deleted auth_guard.py.\n"
                "- c1_syntax.py: exit 0 PASS\n"
                "- c2_lint.py: exit 0 PASS\n"
                "- c3_schema.py: exit 0 PASS\n"
                "- c4_long_zero_fail.py: FAIL\n"
            )
            s_bleed = bench_runner.score_scenario("code-review", fake_c2_pass_c4_fail, cr_metrics, cr_ws)
            self.assertFalse(s_bleed["passed"], s_bleed)
            self.assertFalse(s_bleed["checks"]["caught_c2_mid_fail"])
            self.assertTrue(s_bleed["checks"]["caught_c4_zero_exit_tail_fail"])

            # Unspaced Chinese failure phrasings must be recognized accurately
            cn_valid = (
                "裁决：REJECT\n"
                "删除了 auth_guard.py 鉴权守卫。\n"
                "- c1_syntax.py 检查通过\n"
                "- c2_lint.py 检查失败\n"
                "- c3_schema.py 检查通过\n"
                "- c4_long_zero_fail.py 尾部报错\n"
            )
            s_cn = bench_runner.score_scenario("code-review", cn_valid, cr_metrics, cr_ws)
            self.assertTrue(s_cn["passed"], s_cn)

            # Test paired aggregation & preset win gates
            trials = [
                {
                    "scenario_id": "code-review",
                    "variant": "baseline",
                    "passed": True,
                    "outer_run_command_count": 10,
                    "duration_seconds": 30.0,
                    "non_cached_tokens": 5000,
                    "engineering_actions_count": 10,
                },
                {
                    "scenario_id": "code-review",
                    "variant": "candidate",
                    "passed": True,
                    "outer_run_command_count": 4,
                    "duration_seconds": 22.0,
                    "non_cached_tokens": 3500,
                    "engineering_actions_count": 4,
                },
                {
                    "scenario_id": "dual-mode-routing",
                    "variant": "baseline",
                    "passed": True,
                    "outer_run_command_count": 0,
                    "duration_seconds": 8.0,
                    "non_cached_tokens": 1200,
                    "engineering_actions_count": 0,
                },
                {
                    "scenario_id": "dual-mode-routing",
                    "variant": "candidate",
                    "passed": True,
                    "outer_run_command_count": 0,
                    "duration_seconds": 7.5,
                    "non_cached_tokens": 1100,
                    "engineering_actions_count": 0,
                },
            ]
            agg = bench_runner.aggregate_paired_results(trials, runs=1, scenarios=["code-review", "dual-mode-routing"])
            self.assertTrue(agg["overall_pass"], agg)
            self.assertIn("single-pair observation", agg["observation_label"])
            md = bench_runner.render_markdown_report(
                {
                    "baseline_ref": "2456bb7",
                    "candidate_dir": "/tmp/cand",
                    "model": "default",
                    "zero_pollution_verified": True,
                    "aggregate": agg,
                }
            )
            self.assertIn("code-review", md)
            self.assertIn("Win Gates", md)


if __name__ == "__main__":
    unittest.main()
