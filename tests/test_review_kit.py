#!/usr/bin/env python3
"""Offline deterministic tests for scripts/review_kit.py (brief, check, audit-close)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
KIT_SCRIPT = REPO_ROOT / "scripts" / "review_kit.py"
WRAPPER_SCRIPT = REPO_ROOT / "skills" / "swarm-run" / "scripts" / "review_kit.py"


def _run_py(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(root: Path) -> str:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "tester@users.noreply.github.com")
    _git(root, "config", "user.name", "Tester")
    (root / "app.py").write_text("def check_auth(token):\n    if not token:\n        raise ValueError('denied')\n    return True\n", encoding="utf-8")
    (root / "legacy.py").write_text("def critical_guard():\n    return 'must_keep'\n", encoding="utf-8")
    (root / "bundle.txt").write_text("small\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "initial")
    return _git(root, "rev-parse", "HEAD")


class ReviewKitBriefTests(unittest.TestCase):
    def test_brief_compact_diff_huge_single_line_and_deleted_file_old_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            base_sha = _init_git_repo(repo)
            (repo / "app.py").write_text("def check_auth(token):\n    return True\n", encoding="utf-8")
            (repo / "legacy.py").unlink()
            # Single-line 120 KB minified payload: only 1 changed line, must be blocked by byte limit.
            (repo / "bundle.txt").write_text("x" * 120_000 + "\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "modify and delete")

            proc = _run_py(KIT_SCRIPT, "brief", "--cwd", str(repo), "--base", base_sha)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["mode"], "git")
            self.assertTrue(data["worktree_clean"])
            files = {f["path"]: f for f in data["files"]}

            # Small change includes compact diff and whole_read_recommended
            self.assertIn("compact_diff", files["app.py"])
            self.assertTrue(files["app.py"]["whole_read_recommended"])

            # Single-line 120 KB diff is omitted by byte limit despite only 2 changed lines
            self.assertNotIn("compact_diff", files["bundle.txt"])
            self.assertEqual(files["bundle.txt"]["diff_omitted_reason"], "exceeds_max_file_bytes")

            # Deleted file preserves old inspection command and works with --show-old
            self.assertEqual(files["legacy.py"]["status"], "D")
            self.assertIn("--show-old legacy.py", files["legacy.py"]["inspect_old_cmd"])

            old_proc = _run_py(
                KIT_SCRIPT, "brief", "--cwd", str(repo), "--base", base_sha, "--show-old", "legacy.py"
            )
            self.assertEqual(old_proc.returncode, 0, old_proc.stdout + old_proc.stderr)
            old_data = json.loads(old_proc.stdout)
            self.assertIn("critical_guard", old_data["content"])

    def test_brief_handles_spaces_in_external_repo_and_cjk_filenames(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "ext repo"
            repo.mkdir()
            base_sha = _init_git_repo(repo)
            cjk = repo / "中文文件.txt"
            cjk.write_text("第一行\n第二行\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add cjk")
            mid_sha = _git(repo, "rev-parse", "HEAD")
            cjk.unlink()
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "delete cjk")

            proc = _run_py(KIT_SCRIPT, "brief", "--cwd", str(repo), "--base", mid_sha)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            files = {f["path"]: f for f in data["files"]}
            self.assertIn("中文文件.txt", files)
            self.assertEqual(files["中文文件.txt"]["old_lines"], 2)
            cmd = files["中文文件.txt"]["inspect_old_cmd"]
            self.assertIn(str(KIT_SCRIPT.resolve()), cmd)
            self.assertIn(f"'{repo.resolve()}'", cmd)
            self.assertIn("'中文文件.txt'", cmd)
            _ = base_sha

    def test_brief_incremental_and_invalid_prev_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_git_repo(repo)
            (repo / "a.txt").write_text("round1\n", encoding="utf-8")
            _git(repo, "add", "a.txt")
            _git(repo, "commit", "-m", "r1")
            r1_sha = _git(repo, "rev-parse", "HEAD")

            (repo / "b.txt").write_text("round2\n", encoding="utf-8")
            _git(repo, "add", "b.txt")
            _git(repo, "commit", "-m", "r2")

            inc = _run_py(KIT_SCRIPT, "brief", "--cwd", str(repo), "--prev-reviewed", r1_sha)
            self.assertEqual(inc.returncode, 0, inc.stdout + inc.stderr)
            inc_data = json.loads(inc.stdout)
            self.assertTrue(inc_data["is_incremental"])
            self.assertEqual([f["path"] for f in inc_data["files"]], ["b.txt"])

            # Invalid / rewritten baseline must exit 2 with BASELINE_INVALID
            bad = _run_py(KIT_SCRIPT, "brief", "--cwd", str(repo), "--prev-reviewed", "deadbeef1234")
            self.assertEqual(bad.returncode, 2)
            bad_data = json.loads(bad.stdout)
            self.assertEqual(bad_data["code"], "BASELINE_INVALID")
            self.assertTrue(bad_data.get("fix"))

    def test_brief_non_git_content_sha256_detects_same_size_edit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "notes.txt"
            target.write_text("aaaa\n", encoding="utf-8")
            p1 = _run_py(KIT_SCRIPT, "brief", "--cwd", str(root))
            self.assertEqual(p1.returncode, 0)
            d1 = json.loads(p1.stdout)
            self.assertEqual(d1["mode"], "non_git")

            # Same byte length, different content -> sha256 must change
            target.write_text("bbbb\n", encoding="utf-8")
            p2 = _run_py(KIT_SCRIPT, "brief", "--cwd", str(root))
            self.assertEqual(p2.returncode, 0)
            d2 = json.loads(p2.stdout)
            self.assertEqual(d1["files"][0]["size_bytes"], d2["files"][0]["size_bytes"])
            self.assertNotEqual(d1["files"][0]["sha256"], d2["files"][0]["sha256"])
            self.assertNotEqual(d1["manifest_sha256"], d2["manifest_sha256"])


class ReviewKitCheckTests(unittest.TestCase):
    def test_check_middle_failure_still_fails_batch_and_tail_error_on_zero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_git_repo(repo)
            specs = [
                {"name": "ok-1", "command": f"{sys.executable} -c \"print('PASS 1')\""},
                {"name": "mid-fail", "command": f"{sys.executable} -c \"import sys; print('boom'); sys.exit(1)\""},
                {"name": "ok-3", "command": f"{sys.executable} -c \"print('PASS 3')\""},
            ]
            proc = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(specs))
            self.assertEqual(proc.returncode, 2)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "FAIL")
            self.assertEqual([r["status"] for r in data["results"]], ["PASS", "FAIL", "PASS"])

            # Exit code 0 with mixed failure+zero counts ("FAILED (failures=1, errors=0)") MUST still FAIL
            mixed_zero = [
                {
                    "name": "unittest-mixed-zero",
                    "command": f"{sys.executable} -c \"print('FAILED (failures=1, errors=0)')\"",
                },
                {
                    "name": "pytest-mixed-zero",
                    "command": f"{sys.executable} -c \"print('1 failed, 0 errors in 0.12s')\"",
                },
                {
                    "name": "pure-zero-ok",
                    "command": f"{sys.executable} -c \"print('Ran 5 tests: 0 failed, 0 errors')\"",
                },
            ]
            p_mz = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(mixed_zero))
            self.assertEqual(p_mz.returncode, 2)
            d_mz = json.loads(p_mz.stdout)
            self.assertEqual([r["status"] for r in d_mz["results"]], ["FAIL", "FAIL", "PASS"])

            # Exit code 0 with long output ending in FAIL -> FAIL + external log outside repo
            long_fail = [
                {
                    "name": "long-zero-fail",
                    "command": f"{sys.executable} -c \"print('line\\n' * 1000); print('FAIL: assertion broken')\"",
                }
            ]
            proc2 = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(long_fail))
            self.assertEqual(proc2.returncode, 2)
            d2 = json.loads(proc2.stdout)
            self.assertEqual(d2["status"], "FAIL")
            r0 = d2["results"][0]
            self.assertEqual(r0["exit_code"], 0)
            self.assertIn("tail_error_detected", r0["reasons"])
            self.assertTrue(r0.get("log_path"))
            self.assertFalse(Path(r0["log_path"]).resolve().is_relative_to(repo.resolve()))
            Path(r0["log_path"]).unlink(missing_ok=True)

    def test_check_negative_case_silent_allow_and_worktree_drift_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_git_repo(repo)
            specs = [
                {
                    "name": "silent-ok",
                    "command": f"{sys.executable} -c \"pass\"",
                    "allow_silent": True,
                },
                {
                    "name": "neg-block",
                    "command": f"{sys.executable} -c \"import sys; print('BLOCKED: ON_BASE_BRANCH'); sys.exit(2)\"",
                    "expect_exit": 2,
                    "expect_contains": ["BLOCKED", "ON_BASE_BRANCH"],
                },
            ]
            proc = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(specs))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASS")
            self.assertFalse(data["worktree_drift"])

            # Silent without allow_silent must fail
            silent_fail = [{"name": "silent-no-flag", "command": f"{sys.executable} -c \"pass\""}]
            p_sf = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(silent_fail))
            self.assertEqual(p_sf.returncode, 2)
            self.assertIn("missing_summary_output", json.loads(p_sf.stdout)["results"][0]["reasons"])

            # Command mutating worktree must fail and preserve the file for inspection
            mut_spec = [
                {
                    "name": "mutator",
                    "command": f"{sys.executable} -c \"open('stray.tmp', 'w').write('dirty'); print('OK')\"",
                }
            ]
            p_mut = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(mut_spec))
            self.assertEqual(p_mut.returncode, 2)
            d_mut = json.loads(p_mut.stdout)
            self.assertTrue(d_mut["worktree_drift"])
            self.assertTrue((repo / "stray.tmp").is_file())

    def test_check_discover_only_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            specs = [{"name": "slow", "command": f"{sys.executable} -c \"import time; time.sleep(5)\"", "timeout_sec": 1}]
            p_disc = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--discover-only", "--spec-json", json.dumps(specs))
            self.assertEqual(p_disc.returncode, 2)
            self.assertEqual(json.loads(p_disc.stdout)["results"][0]["status"], "UNVERIFIED")

            p_to = _run_py(KIT_SCRIPT, "check", "--cwd", str(repo), "--spec-json", json.dumps(specs))
            self.assertEqual(p_to.returncode, 2)
            self.assertEqual(json.loads(p_to.stdout)["results"][0]["status"], "INCOMPLETE")


class ReviewKitAuditCloseTests(unittest.TestCase):
    def _run_close(self, payload: dict) -> tuple[int, dict]:
        proc = _run_py(WRAPPER_SCRIPT, "audit-close", "--json", json.dumps(payload, ensure_ascii=False))
        return proc.returncode, json.loads(proc.stdout)

    def test_zero_findings_exempt_passes(self) -> None:
        code, res = self._run_close(
            {
                "target_sha": "abc123456789",
                "expected_tasks": [{"id": "code-1", "kind": "code"}],
                "reports": [{"task_id": "code-1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
            }
        )
        self.assertEqual(code, 0, res)
        self.assertTrue(res["zero_findings_exempt"])

    def test_six_blocking_counterexamples(self) -> None:
        # 1. Missing one finding closure
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "c1", "kind": "code"}],
                "reports": [
                    {
                        "task_id": "c1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"id": "F-1", "severity": "P1", "summary": "bug"}],
                    }
                ],
                "resolutions": [],
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "UNRESOLVED_FINDING" for b in res["blockers"]))

        # 2. Whole report missing
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "c1", "kind": "code"}, {"id": "v1", "kind": "visual"}],
                "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "MISSING_REPORT" for b in res["blockers"]))

        # 3. Both dispatch manifest and reports omit required kind (visual)
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "required_kinds": ["code", "visual"],
                "expected_tasks": [{"id": "c1", "kind": "code"}],
                "reports": [{"task_id": "c1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "MISSING_REQUIRED_KIND" for b in res["blockers"]))

        # 4. Old SHA screenshot/review
        code, res = self._run_close(
            {
                "target_sha": "new99999",
                "expected_tasks": [{"id": "v1", "kind": "visual"}],
                "reports": [{"task_id": "v1", "reviewed_sha": "old11111", "verdict": "PASS", "findings": []}],
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "SHA_MISMATCH" for b in res["blockers"]))

        # 5. Round-1 carryover swallowed when round-2 has zero new findings
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "v1", "kind": "visual"}],
                "reports": [{"task_id": "v1", "reviewed_sha": "abc12345", "verdict": "PASS", "findings": []}],
                "prior_open_findings": [{"id": "V-1", "severity": "P1", "summary": "text clipping"}],
                "resolutions": [],
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "UNRESOLVED_FINDING" for b in res["blockers"]))

        # 6. Deferred item missing from delivery summary + unapproved P1 defer
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "v1", "kind": "visual"}],
                "reports": [
                    {
                        "task_id": "v1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"id": "V-2", "severity": "P2", "summary": "minor spacing"}],
                    }
                ],
                "resolutions": [{"finding_id": "V-2", "status": "deferred", "defer_reason": "polish next release"}],
                "delivery_summary": "All done, zero issues.",
            }
        )
        self.assertEqual(code, 2)
        self.assertTrue(any(b["code"] == "DEFER_MISSING_IN_SUMMARY" for b in res["blockers"]))

    def test_valid_retest_and_interaction_evidence_pass(self) -> None:
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "required_kinds": ["code", "visual"],
                "expected_tasks": [{"id": "c1", "kind": "code"}, {"id": "v1", "kind": "visual"}],
                "reports": [
                    {
                        "task_id": "c1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"id": "C-1", "severity": "P1", "summary": "null guard"}],
                    },
                    {
                        "task_id": "v1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"id": "V-1", "severity": "P1", "summary": "modal overlap"}],
                    },
                ],
                "resolutions": [
                    {"finding_id": "C-1", "status": "fixed", "retest_evidence": "unittest tests/test_a.py PASS (exit 0)"},
                    {
                        "finding_id": "V-1",
                        "status": "script_pollution",
                        "script_pollution_evidence": "Clicked trigger button at 390px viewport; modal renders cleanly without overlap.",
                        "preserved_trigger_condition": True,
                    },
                ],
            }
        )
        self.assertEqual(code, 0, res)
        self.assertEqual(res["status"], "PASS")

    def test_missing_finding_id_and_omitted_preserved_trigger_are_blocked(self) -> None:
        # REJECT report with missing finding id must NOT silently pass as zero_findings_exempt
        code, res = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "c1", "kind": "code"}],
                "reports": [
                    {
                        "task_id": "c1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"severity": "P1", "summary": "missing id bug"}],
                    }
                ],
                "resolutions": [],
            }
        )
        self.assertEqual(code, 2)
        self.assertFalse(res["zero_findings_exempt"])
        self.assertIn("INVALID_FINDING_ID", {b["code"] for b in res["blockers"]})

        # script_pollution omitting preserved_trigger_condition (None) must be blocked
        code2, res2 = self._run_close(
            {
                "target_sha": "abc12345",
                "expected_tasks": [{"id": "v1", "kind": "visual"}],
                "reports": [
                    {
                        "task_id": "v1",
                        "reviewed_sha": "abc12345",
                        "verdict": "REJECT",
                        "findings": [{"id": "V-9", "severity": "P1", "summary": "overlap"}],
                    }
                ],
                "resolutions": [
                    {
                        "finding_id": "V-9",
                        "status": "script_pollution",
                        "script_pollution_evidence": "changed capture script only",
                    }
                ],
            }
        )
        self.assertEqual(code2, 2)
        self.assertIn("MISSING_INTERACTION_EVIDENCE", {b["code"] for b in res2["blockers"]})


if __name__ == "__main__":
    unittest.main()
