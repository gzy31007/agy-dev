#!/usr/bin/env python3
"""Unit tests for skills/swarm-retro/scripts/digest_transcript.py."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DIGEST_SCRIPT = REPO_ROOT / "skills" / "swarm-retro" / "scripts" / "digest_transcript.py"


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


def _write_transcript(brain_root: Path, conv_id: str, entries: list[dict]) -> None:
    log_dir = brain_root / conv_id / ".system_generated" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(item, ensure_ascii=False) for item in entries) + "\n"
    (log_dir / "transcript.jsonl").write_text(body, encoding="utf-8")


class DigestTranscriptTests(unittest.TestCase):
    def test_structured_child_discovery_and_foreign_uuid_isolation(self) -> None:
        main_id = "11111111-1111-4111-8111-111111111111"
        swarm_single = "22222222-2222-4222-8222-222222222222"
        swarm_shard = "33333333-3333-4333-8333-333333333333"
        subagent_child = "44444444-4444-4444-8444-444444444444"
        sender_child = "55555555-5555-4555-8555-555555555555"
        recip_child = "66666666-6666-4666-8666-666666666666"
        extra_child = "77777777-7777-4777-8777-777777777777"
        missing_child = "88888888-8888-4888-8888-888888888888"
        foreign_issue = "99999999-9999-4999-8999-999999999901"
        foreign_read = "99999999-9999-4999-8999-999999999902"
        foreign_user = "99999999-9999-4999-8999-999999999903"
        foreign_cmd_json = "99999999-9999-4999-8999-999999999904"

        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            _write_transcript(brain, main_id, [
                {"step_index": 1, "type": "USER_INPUT", "content": f"Check issue referencing {foreign_user} and self {main_id}"},
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "exit_code": 0,
                    "content": (
                        "Created At: 2026-12-16T01:00:00Z\nCompleted At: 2026-12-16T01:00:01Z\n"
                        f'Command exited with code 0.\n\nCommand output:\nIssue #5 quotes {foreign_issue}\n'
                        f'{{"status":"added","conversation_id":"{foreign_cmd_json}"}}\n'
                    ),
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "content": (
                        "Created At: 2026-12-16T01:00:02Z\nShowing lines 1-5 of 5\n"
                        f'1: {{"status":"added","conversation_id":"{foreign_read}"}}\n'
                    ),
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": (
                        "Created At: 2026-12-16T01:00:03Z\nCompleted At: 2026-12-16T01:00:04Z\n"
                        + json.dumps({"status": "added", "name": "worker-a", "conversation_id": swarm_single})
                    ),
                },
                {
                    "step_index": 5,
                    "type": "GENERIC",
                    "content": json.dumps({
                        "status": "added",
                        "workers": [
                            {"name": "reader-1", "conversation_id": swarm_shard},
                            {"name": "reader-2", "conversation_id": missing_child},
                        ],
                    }),
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "content": (
                        "Created At: 2026-12-16T01:00:05Z\nCreated the following subagent:\n"
                        + json.dumps({"conversationId": subagent_child, "role": "Reviewer"})
                    ),
                },
                {
                    "step_index": 7,
                    "type": "SYSTEM_MESSAGE",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-16Z sender={sender_child} content=Round 1 REJECT\n</SYSTEM_MESSAGE>",
                },
                {
                    "step_index": 8,
                    "type": "PLANNER_RESPONSE",
                    "content": "Sending follow-up",
                    "tool_calls": [{
                        "name": "send_message",
                        "args": {"Recipient": f'"{recip_child}"', "Message": '"Please re-check."'},
                    }],
                },
            ])
            for cid in (
                swarm_single,
                swarm_shard,
                subagent_child,
                sender_child,
                recip_child,
                extra_child,
                foreign_issue,
                foreign_read,
                foreign_user,
                foreign_cmd_json,
            ):
                _write_transcript(brain, cid, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": f"session {cid[:8]}"}])

            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                main_id,
                "--brain-root",
                str(brain),
                "--extra-ids",
                f"{extra_child},{missing_child}",
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            expected_children = sorted([
                swarm_single,
                swarm_shard,
                subagent_child,
                sender_child,
                recip_child,
                extra_child,
            ])
            self.assertEqual(data["child_ids"], expected_children)
            for foreign in (foreign_issue, foreign_read, foreign_user, foreign_cmd_json, missing_child, main_id):
                self.assertNotIn(foreign, data["child_ids"])
            self.assertEqual(len(data["files"]), 1 + len(expected_children))
            for item in data["files"]:
                p = Path(item["path"])
                self.assertTrue(p.is_file())
                self.assertEqual(p.parent, out_dir.resolve())

    def test_structural_dehydration_bounds_errors_and_collapses_bulky_reads(self) -> None:
        main_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        reviewer_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        huge_read = "Showing lines 1-400 of 400\n" + ("1: benign code line\n" * 400)
        huge_error = "VERIFY FAIL: unit test failed\n" + ("Traceback line detail\n" * 600) + "TAIL_ASSERTION_MARKER"
        secret_thinking = "INTERNAL_THINKING_SHOULD_BE_DROPPED" * 20

        with tempfile.TemporaryDirectory() as td:
            brain = Path(td)
            _write_transcript(brain, main_id, [
                {"step_index": 1, "type": "USER_INPUT", "content": "No, do not use regexes; try structural digest."},
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "thinking": secret_thinking,
                    "content": "Checking files and running tests.",
                    "tool_calls": [
                        {"name": "read_file", "args": {"Path": '"/repo/a.py"', "Content": '"BULKY_ARG_DROP"'}},
                        {"name": "run_command", "args": {"CommandLine": '"python3 -m unittest"'}},
                        {"name": "send_message", "args": {"Recipient": f'"{reviewer_id}"', "Message": '"Please review fixes."'}},
                    ],
                },
                {"step_index": 3, "type": "GENERIC", "content": "Created At: 2026-12-16\n" + huge_read},
                {"step_index": 4, "type": "GENERIC", "status": "FAILED", "error": "tool crashed", "exit_code": 2, "content": huge_error},
                {
                    "step_index": 5,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
                        f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-16Z sender={reviewer_id} content=Round 1 REJECT: P1-1 missing check\n</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "content": "Checks: 1/2 passed, 1 failed\n## [FAIL (exit 2)] test_gate",
                },
            ])
            _write_transcript(brain, reviewer_id, [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Reviewer finished with PASS."},
            ])

            proc = _run_py(DIGEST_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)

            expected_default_dir = brain / main_id / "scratch" / "retro-digest"
            self.assertEqual(Path(data["output_dir"]), expected_default_dir)
            self.assertEqual(data["child_ids"], [reviewer_id])
            self.assertEqual(data["total_raw_bytes"], sum(f["raw_bytes"] for f in data["files"]))
            self.assertEqual(data["total_digest_bytes"], sum(f["digest_bytes"] for f in data["files"]))
            self.assertLess(data["total_digest_bytes"], data["total_raw_bytes"])

            main_meta = next(f for f in data["files"] if f["role"] == "main")
            main_md = Path(main_meta["path"]).read_text(encoding="utf-8")
            self.assertEqual(main_meta["digest_bytes"], len(main_md.encode("utf-8")))
            self.assertIn("No, do not use regexes; try structural digest.", main_md)
            self.assertIn("Checking files and running tests.", main_md)
            self.assertIn("read_file(/repo/a.py)", main_md)
            self.assertIn("run_command(python3 -m unittest)", main_md)
            self.assertIn("Please review fixes.", main_md)
            self.assertIn("Round 1 REJECT: P1-1 missing check", main_md)
            self.assertIn("tool crashed", main_md)
            self.assertIn("TAIL_ASSERTION_MARKER", main_md)
            self.assertIn("[truncated ", main_md)
            self.assertIn("[omitted ", main_md)
            self.assertIn("Checks: 1/2 passed, 1 failed", main_md)
            self.assertNotIn("INTERNAL_THINKING_SHOULD_BE_DROPPED", main_md)
            self.assertNotIn("BULKY_ARG_DROP", main_md)

    def test_sanitizes_nul_control_chars_and_ansi_sequences(self) -> None:
        conv_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            _write_transcript(brain, conv_id, [
                {"step_index": 1, "type": "USER_INPUT", "content": "Check build\x07 with\tindent"},
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "content": "\x1b[32mRunning build\x1b[0m",
                    "tool_calls": [
                        {"name": "run_command", "args": {"CommandLine": '"vite build \x00\x1b[33m--debug\x1b[0m"'}},
                    ],
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "status": "FAILED",
                    "exit_code": 1,
                    "error": "\x1b[31mFatal\x00Error\x1b[0m",
                    "content": (
                        "\x1b]0;build-window\x07"
                        "\x1b[31mError: Rollup failed on \x00commonjsHelpers.js\x1b[0m\n"
                        "See \x1b]8;;https://example.com/docs\x1b\\guide\x1b]8;;\x1b\\\x07\x08\x7f\n"
                        "\tkept-tab-line"
                    ),
                },
            ])

            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                conv_id,
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            main_md = Path(data["files"][0]["path"]).read_text(encoding="utf-8")

            self.assertNotIn("\x00", main_md)
            self.assertIsNone(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", main_md), main_md)
            for remnant in ("[31m", "[32m", "[33m", "[0m", "build-window", "https://example.com/docs"):
                self.assertNotIn(remnant, main_md)
            self.assertIn("Check build with\tindent", main_md)
            self.assertIn("Running build", main_md)
            self.assertIn("FatalError", main_md)
            self.assertIn("Error: Rollup failed on commonjsHelpers.js", main_md)
            self.assertIn("See guide", main_md)
            self.assertIn("\tkept-tab-line", main_md)

    def test_discovers_multi_profile_and_returns_exit_2_with_fix_on_errors(self) -> None:
        conv_id = "66666666-6666-4666-8666-666666666666"
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            prof_brain = fake_home / ".agy-profiles" / "2" / ".gemini" / "antigravity-cli" / "brain"
            _write_transcript(prof_brain, conv_id, [
                {"step_index": 1, "type": "COMMAND", "exit_code": 2, "content": "gate failed"},
            ])
            env = {**os.environ, "HOME": str(fake_home)}
            env.pop("ANTIGRAVITY_BRAIN_ROOT", None)
            env.pop("ANTIGRAVITY_CONVERSATION_ID", None)

            proc = subprocess.run(
                [sys.executable, str(DIGEST_SCRIPT), "--conversation-id", conv_id],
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
            self.assertEqual(len(data["files"]), 1)

            missing_arg = subprocess.run(
                [sys.executable, str(DIGEST_SCRIPT)],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(missing_arg.returncode, 2)
            missing_data = json.loads(missing_arg.stdout)
            self.assertTrue(missing_data.get("error"))
            self.assertTrue(missing_data.get("fix"))

            not_found = subprocess.run(
                [sys.executable, str(DIGEST_SCRIPT), "--conversation-id", "00000000-0000-4000-8000-000000000000"],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(not_found.returncode, 2)
            nf_data = json.loads(not_found.stdout)
            self.assertTrue(nf_data.get("error"))
            self.assertTrue(nf_data.get("fix"))

    def test_tool_call_argument_summaries_for_read_edit_checks_and_workflow(self) -> None:
        conv_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        truncated_edits = '[{"path":"skills/grilling/SKILL.md","hunks":[{"target":"HUGE_BODY_DROP'
        checks_json = json.dumps([
            {"name": "validate_plugin", "command": "python3 scripts/validate_plugin.py"},
            {"name": "eval_strict", "command": "python3 scripts/eval_runner.py --dry-run --strict-lenses"},
        ])
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            _write_transcript(brain, conv_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Inspecting and updating files.",
                    "tool_calls": [
                        {"name": "read_file", "args": {"Path": '"/repo/skills/grilling/SKILL.md"', "StartLine": "10", "EndLine": "60"}},
                        {"name": "read_file", "args": {"Path": '"/tmp/ui-shot.png"'}},
                        {"name": "edit_file", "args": {"Path": '"/repo/agents/agy-code-reviewer.md"', "Replacement": '"BULKY_REPLACE_DROP"'}},
                        {"name": "write_file", "args": {"Path": '"/repo/notes.md"', "Content": '"BULKY_WRITE_DROP"'}},
                        {"name": "mcp_agy-fast_fast_apply_edits", "args": {"edits": truncated_edits, "toolSummary": '"Batch edit"'}},
                        {"name": "mcp_agy-fast_fast_run_checks", "args": {"commands": checks_json}},
                        {"name": "mcp_agy-fast_fast_batch_search", "args": {"toolSummary": '"Search lenses"', "queries": '[{"pattern":"grilling"}]'}},
                        {"name": "run_workflow", "args": {"Description": '"Parallel retro audit"', "Script": '"SECRET_SCRIPT_BODY"'}},
                    ],
                },
            ])
            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                conv_id,
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            main_md = Path(data["files"][0]["path"]).read_text(encoding="utf-8")

            self.assertIn("read_file(/repo/skills/grilling/SKILL.md:10-60)", main_md)
            self.assertIn("read_file(/tmp/ui-shot.png)", main_md)
            self.assertIn("edit_file(/repo/agents/agy-code-reviewer.md)", main_md)
            self.assertIn("write_file(/repo/notes.md)", main_md)
            self.assertIn("mcp_agy-fast_fast_apply_edits(skills/grilling/SKILL.md)", main_md)
            self.assertIn("mcp_agy-fast_fast_run_checks(validate_plugin, eval_strict)", main_md)
            self.assertIn("mcp_agy-fast_fast_batch_search(Search lenses)", main_md)
            self.assertIn("run_workflow(Parallel retro audit)", main_md)
            for secret in ("BULKY_REPLACE_DROP", "BULKY_WRITE_DROP", "HUGE_BODY_DROP", "SECRET_SCRIPT_BODY"):
                self.assertNotIn(secret, main_md)

    def test_workflow_child_discovery_and_finish_payload_preservation(self) -> None:
        main_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        wf_async_child = "12121212-1212-4121-8121-121212121212"
        wf_sync_child = "34343434-3434-4343-8343-343434343434"
        wf_colon_role_child = "56565656-5656-4565-8565-565656565656"
        wf_cmd_log_child = "23232323-2323-4232-8232-232323232323"
        wf_sync_cmd_log_child = "45454545-4545-4454-8454-454545454545"
        wf_timeout_child = "67676767-6767-4676-8676-676767676767"
        foreign_quoted_agent = "99999999-9999-4999-8999-999999999911"
        foreign_read_agent = "99999999-9999-4999-8999-999999999912"
        foreign_cmd_agent = "99999999-9999-4999-8999-999999999913"
        foreign_bg_cmd_agent = "99999999-9999-4999-8999-999999999914"
        foreign_checks_agent = "99999999-9999-4999-8999-999999999915"
        foreign_slice_agent = "99999999-9999-4999-8999-999999999916"
        foreign_quoted_task_agent = "99999999-9999-4999-8999-999999999917"
        peer_sender = "78787878-7878-4787-8787-787878787878"

        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            _write_transcript(brain, main_id, [
                {
                    "step_index": 1,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
                        "<SYSTEM_MESSAGE>\n"
                        f"[Message] timestamp=2026-12-25Z sender={main_id}/task-255 priority=MESSAGE_PRIORITY_HIGH "
                        f'content=Task id "{main_id}/task-255" finished with result:\n'
                        "The tool's output was truncated due to being too long. You can find the full output in a file at file:///tmp/out.txt.\n\n"
                        "Here is a preview with the middle of the output truncated:\n"
                        "Duration: 2m18s\n"
                        'Workflow "Parallel blind review" completed.\n'
                        "Logs:\n"
                        "Command exited with code 1.\n"
                        "[FAIL (exit 2)] unit_tests\n"
                        f'- [agent:agy-code-reviewer] Perspective A: done ({wf_async_child}): "REJECT"\n'
                        f'- [agent:agy-code-reviewer] Scope: scripts & tests: failed ({wf_colon_role_child}): "timeout"\r\n'
                        f'- [agent:agy-code-reviewer] Log Reader: done ({wf_cmd_log_child})   \n'
                        "</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": (
                        "Created At: 2026-12-25T01:00:00Z\n"
                        'Duration: 18s\nWorkflow "Quick scout" completed.\n'
                        "Command exited with code 1.\n"
                        f'- [agent:agy-scout] Scout A: done ({wf_sync_child}): "ok"\n'
                        f'- [agent:agy-scout] Scout B: done ({wf_sync_cmd_log_child}): "ok"\n'
                    ),
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "content": (
                        'Workflow "Timed out workflow" timed out.\n'
                        f'- [agent:agy-scout] Scout T: timed out ({wf_timeout_child})\n'
                    ),
                },
                {
                    "step_index": 4,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        "<SYSTEM_MESSAGE>\n"
                        f"[Message] timestamp=2026-12-25Z sender={peer_sender} content=Quoting log:\n"
                        f"[Message] timestamp=2026-12-25Z sender={main_id}/task-88 content=Task id \"{main_id}/task-88\" finished with result:\n"
                        'Workflow "Quoted" completed.\n'
                        f'- [agent:agy-scout] Fake: done ({foreign_quoted_agent}): "ignore"\n'
                        f'- [agent:agy-scout] FakeTask: done ({foreign_quoted_task_agent}): "ignore"\n'
                        "</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 5,
                    "type": "GENERIC",
                    "content": (
                        "Showing lines 1-3 of 3\n"
                        '1: Workflow "Doc example" completed.\n'
                        f'2: - [agent:agy-scout] Doc: done ({foreign_read_agent}): "ignore"\n'
                    ),
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "exit_code": 0,
                    "content": (
                        'Command exited with code 0.\nDuration: 2s\n'
                        f'- [agent:agy-scout] Cmd: done ({foreign_cmd_agent}): "ignore"\n'
                    ),
                },
                {
                    "step_index": 7,
                    "type": "SYSTEM_MESSAGE",
                    "content": (
                        "<SYSTEM_MESSAGE>\n"
                        f"[Message] timestamp=2026-12-25Z sender={main_id}/task-99 priority=MESSAGE_PRIORITY_HIGH "
                        f'content=Task id "{main_id}/task-99" finished with result:\n'
                        'Command exited with code 0.\nCommand output:\n'
                        'Workflow "Not a real workflow" completed.\n'
                        f'- [agent:agy-scout] BgCmd: done ({foreign_bg_cmd_agent}): "ignore"\n'
                        "</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 8,
                    "type": "GENERIC",
                    "content": (
                        "Checks: 1/1 passed, 0 failed\n"
                        'Workflow "Inside check output" completed.\n'
                        f'- [agent:agy-scout] CheckFake: done ({foreign_checks_agent}): "ignore"\n'
                    ),
                },
                {
                    "step_index": 9,
                    "type": "GENERIC",
                    "content": (
                        "## Slice tests/fixture.md:1-10\n"
                        'Workflow "Inside slice" completed.\n'
                        f'- [agent:agy-scout] SliceFake: done ({foreign_slice_agent}): "ignore"\n'
                    ),
                },
            ])

            long_verdict = (
                "- **裁决**：`REJECT`\n- **阻断项**（P1）：scripts/lint_skill.py:20 missing left boundary\n"
                + ("Detail line for truncation coverage.\n" * 60)
                + "TAIL_FINISH_VERDICT_MARKER"
            )
            _write_transcript(brain, wf_async_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"result": json.dumps(long_verdict, ensure_ascii=False)}},
                    ],
                },
            ])
            _write_transcript(brain, wf_sync_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"result": {"verdict": "PASS", "p1": 0}}},
                    ],
                },
            ])
            _write_transcript(brain, wf_colon_role_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"result": '"Truncated string verdict without closing quote\\nP1-1'}},
                    ],
                },
            ])
            _write_transcript(brain, wf_cmd_log_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"result": False}},
                    ],
                },
            ])
            _write_transcript(brain, wf_sync_cmd_log_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"result": 0}},
                    ],
                },
            ])
            _write_transcript(brain, wf_timeout_child, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {"name": "finish", "args": {"status": "timed_out"}},
                    ],
                },
            ])
            for cid in (
                peer_sender,
                foreign_quoted_agent,
                foreign_read_agent,
                foreign_cmd_agent,
                foreign_bg_cmd_agent,
                foreign_checks_agent,
                foreign_slice_agent,
                foreign_quoted_task_agent,
            ):
                _write_transcript(brain, cid, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": "noop"}])

            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                main_id,
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            expected = sorted([
                wf_async_child,
                wf_sync_child,
                wf_colon_role_child,
                wf_cmd_log_child,
                wf_sync_cmd_log_child,
                wf_timeout_child,
                peer_sender,
            ])
            self.assertEqual(data["child_ids"], expected)
            for foreign in (
                foreign_quoted_agent,
                foreign_read_agent,
                foreign_cmd_agent,
                foreign_bg_cmd_agent,
                foreign_checks_agent,
                foreign_slice_agent,
                foreign_quoted_task_agent,
            ):
                self.assertNotIn(foreign, data["child_ids"])

            files_by_id = {item["conv_id"]: Path(item["path"]).read_text(encoding="utf-8") for item in data["files"]}
            self.assertIn("[finish]", files_by_id[wf_async_child])
            self.assertIn("REJECT", files_by_id[wf_async_child])
            self.assertIn("TAIL_FINISH_VERDICT_MARKER", files_by_id[wf_async_child])
            self.assertIn("[truncated ", files_by_id[wf_async_child])
            self.assertIn("[finish]", files_by_id[wf_sync_child])
            self.assertIn('"verdict": "PASS"', files_by_id[wf_sync_child])
            self.assertIn("Truncated string verdict without closing quote", files_by_id[wf_colon_role_child])
            self.assertIn("[finish]\nfalse", files_by_id[wf_cmd_log_child])
            self.assertIn("[finish]\n0", files_by_id[wf_sync_cmd_log_child])
            self.assertIn('"status": "timed_out"', files_by_id[wf_timeout_child])
            self.assertNotIn(f"from={main_id[:8]}", files_by_id[main_id])

    def test_short_code_expansion_collision_and_multi_hop_upstream_lineage(self) -> None:
        plan_id = "10101010-1111-4111-8111-111111111111"
        scout_id = "20202020-2222-4222-8222-222222222222"
        exec1_id = "30303030-3333-4333-8333-333333333333"
        exec2_id = "40404040-4444-4444-8444-444444444444"
        reviewer_id = "50505050-5555-4555-8555-555555555555"
        extra_id = "60606060-6666-4666-8666-666666666666"
        foreign_test_uuid = "99999999-9999-4999-8999-999999999988"
        coll_a = "deadbeef-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        coll_b = "deadbeef-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            spec_path = brain / plan_id / "spec.md"
            spec_path.parent.mkdir(parents=True, exist_ok=True)
            spec_path.write_text(f"<!-- agy-source-sessions: {plan_id} -->\n# Plan Spec\n", encoding="utf-8")

            ckpt_path = brain / exec1_id / "scratch" / "checkpoint.md"
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            ckpt_path.write_text(
                f"<!-- agy-source-sessions: {plan_id},{exec1_id} -->\n# Exec1 Checkpoint\n",
                encoding="utf-8",
            )

            # Non-contract source file containing a test marker must NEVER be harvested
            test_src = Path(td) / "test_digest_transcript.py"
            test_src.write_text(
                f"<!-- agy-source-sessions: {foreign_test_uuid} -->\n# fake test fixture\n",
                encoding="utf-8",
            )

            _write_transcript(brain, plan_id, [
                {"step_index": 1, "type": "USER_INPUT", "content": "/agy-dev:grilling"},
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": "Created the following subagent:\n" + json.dumps({"conversationId": scout_id, "role": "Scout"}),
                },
            ])
            _write_transcript(brain, scout_id, [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Scout report"},
            ])
            _write_transcript(brain, exec1_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading spec",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(spec_path))}}],
                },
            ])
            _write_transcript(brain, exec2_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading checkpoint",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(ckpt_path))}}],
                },
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading non-contract test source",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(test_src))}}],
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "content": (
                        "Showing lines 1-2 of 2\n"
                        f"1: <!-- agy-source-sessions: {foreign_test_uuid} -->\n"
                        "2: # fake test fixture\n"
                    ),
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": "Created the following subagent:\n" + json.dumps({"conversationId": reviewer_id, "role": "Reviewer"}),
                },
            ])
            for cid in (reviewer_id, extra_id, foreign_test_uuid, coll_a, coll_b):
                _write_transcript(brain, cid, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": f"session {cid[:8]}"}])

            # 8-char short code for both --conversation-id and --extra-ids
            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                "40404040",
                "--extra-ids",
                "60606060",
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["conversation_id"], exec2_id)
            self.assertEqual(data["upstream_ids"], sorted([plan_id, exec1_id]))
            self.assertEqual(data["child_ids"], sorted([scout_id, reviewer_id, extra_id]))
            self.assertNotIn(foreign_test_uuid, data["upstream_ids"])
            self.assertNotIn(foreign_test_uuid, data["child_ids"])

            roles_by_id = {f["conv_id"]: f["role"] for f in data["files"]}
            names_by_id = {f["conv_id"]: Path(f["path"]).name for f in data["files"]}
            self.assertEqual(roles_by_id[exec2_id], "main")
            self.assertEqual(roles_by_id[plan_id], "upstream")
            self.assertEqual(roles_by_id[exec1_id], "upstream")
            self.assertEqual(roles_by_id[scout_id], "child")
            self.assertEqual(roles_by_id[reviewer_id], "child")
            self.assertEqual(roles_by_id[extra_id], "child")
            self.assertTrue(names_by_id[exec2_id].startswith("main-"))
            self.assertTrue(names_by_id[plan_id].startswith("upstream-"))
            self.assertTrue(names_by_id[scout_id].startswith("child-"))

            # Short code collision returns exit 2 + fix + candidates
            p_coll = _run_py(DIGEST_SCRIPT, "--conversation-id", "deadbeef", "--brain-root", str(brain))
            self.assertEqual(p_coll.returncode, 2)
            d_coll = json.loads(p_coll.stdout)
            self.assertTrue(d_coll.get("fix"))
            self.assertEqual(d_coll.get("candidates"), [coll_a, coll_b])

            # Missing extra short code returns exit 2 + fix
            p_bad_extra = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                "40404040",
                "--extra-ids",
                "00000000",
                "--brain-root",
                str(brain),
            )
            self.assertEqual(p_bad_extra.returncode, 2)
            self.assertTrue(json.loads(p_bad_extra.stdout).get("fix"))

    def test_deleted_spec_falls_back_to_transcript_read_output(self) -> None:
        plan_id = "70707070-1111-4111-8111-111111111111"
        exec_id = "80808080-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            deleted_spec_path = brain / plan_id / "spec.md"

            _write_transcript(brain, plan_id, [
                {"step_index": 1, "type": "USER_INPUT", "content": "/agy-dev:to-spec"},
            ])
            _write_transcript(brain, exec_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading spec that was later deleted from disk",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(deleted_spec_path))}}],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": (
                        "Showing lines 1-3 of 3\n"
                        f"<!-- agy-source-sessions: {plan_id} -->\n"
                        "# Deleted Plan Spec\n"
                    ),
                },
            ])
            self.assertFalse(deleted_spec_path.exists())

            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                "80808080",
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["conversation_id"], exec_id)
            self.assertEqual(data["upstream_ids"], [plan_id])
            roles_by_id = {f["conv_id"]: f["role"] for f in data["files"]}
            self.assertEqual(roles_by_id[exec_id], "main")
            self.assertEqual(roles_by_id[plan_id], "upstream")

    def test_preserves_ask_question_titles_and_long_answers(self) -> None:
        conv_id = "f1f1f1f1-1111-4111-8111-111111111111"
        questions_json = json.dumps([
            {"question": "是否启用默认上下文轻注入", "options": ["(Recommended) 启用", "跳过"]},
            {"question": "带图子目录如何导入资料库", "options": ["(Recommended) 整体作为资料包", "逐文件拆开"]},
            {"question": "等待态反馈粒度偏好", "options": ["(Recommended) 极简阶段微词", "详细进度日志"]},
        ], ensure_ascii=False)
        truncated_questions = '[{"question":"截断参数降级提取测试","options":["(Recommended) 确认'
        long_answer = (
            "Duration: 7m6s\n"
            "A1: (Recommended) 启用默认上下文轻注入，并避免重复注入已选笔记内容，同时在输入框下方保持可随时关闭的轻提示\n"
            "A2: (Recommended) 整体作为资料包导入，同时保留图片与文字的相对引用路径不丢失，方便后续章节直接复用原文配图\n"
            "A3: (Recommended) 极简阶段微词提示即可，不要在侧边栏刷屏展示冗长日志或技术堆栈\n"
            "Verify failed on previous run\n"
            "Command exited with code 1."
        )
        self.assertGreater(len(long_answer), 180)
        huge_answer = (
            "Duration: 9m12s\n"
            "A1: HEAD_ASK_MARKER " + ("用户详细自定义补充说明。" * 180) + " TAIL_ASK_MARKER"
        )
        self.assertGreater(len(huge_answer), 1500)
        with tempfile.TemporaryDirectory() as td:
            brain = Path(td) / "brain"
            out_dir = Path(td) / "out"
            _write_transcript(brain, conv_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "请确认 D5~D7。",
                    "tool_calls": [
                        {"name": "ask_question", "args": {"questions": questions_json}},
                    ],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": f"Created At: 2026-12-28T10:00:00Z\n{long_answer}",
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "exit_code": 0,
                    "content": "A1: command stdout should not be misclassified as ask_question answer " + ("x" * 220),
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": "Duration: 2s - task a1: failed\nCommand exited with code 1.\nEncountered error: boom",
                },
                {
                    "step_index": 5,
                    "type": "GENERIC",
                    "content": "a1: note\nEncountered error: lowercase prefix failure",
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "status": "FAILED",
                    "error": "ask_question rpc failed",
                    "content": "Duration: 1s\nA1: partial reply",
                },
                {
                    "step_index": 7,
                    "type": "PLANNER_RESPONSE",
                    "content": "截断参数测试。",
                    "tool_calls": [
                        {"name": "ask_question", "args": {"questions": truncated_questions}},
                    ],
                },
                {
                    "step_index": 8,
                    "type": "GENERIC",
                    "content": huge_answer,
                },
            ])
            proc = _run_py(
                DIGEST_SCRIPT,
                "--conversation-id",
                conv_id,
                "--brain-root",
                str(brain),
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            main_md = Path(data["files"][0]["path"]).read_text(encoding="utf-8")

            self.assertIn("ask_question(是否启用默认上下文轻注入, 带图子目录如何导入资料库, 等待态反馈粒度偏好)", main_md)
            self.assertIn("ask_question(截断参数降级提取测试)", main_md)
            self.assertIn("## Step 2 [ASK_ANSWER]", main_md)
            self.assertNotIn("## Step 2 [GENERIC ERROR", main_md)
            self.assertIn("A1: (Recommended) 启用默认上下文轻注入", main_md)
            self.assertIn("A2: (Recommended) 整体作为资料包导入", main_md)
            self.assertIn("A3: (Recommended) 极简阶段微词提示即可", main_md)
            self.assertIn("Verify failed on previous run", main_md)
            self.assertIn("Command exited with code 1.", main_md)
            self.assertNotIn("## Step 3 [ASK_ANSWER]", main_md)
            self.assertIn("- Step 3 [GENERIC]:", main_md)
            self.assertIn("## Step 4 [GENERIC ERROR exit=1]", main_md)
            self.assertNotIn("## Step 4 [ASK_ANSWER]", main_md)
            self.assertIn("## Step 5 [GENERIC ERROR]", main_md)
            self.assertNotIn("## Step 5 [ASK_ANSWER]", main_md)
            self.assertIn("## Step 6 [GENERIC ERROR status=FAILED]", main_md)
            self.assertNotIn("## Step 6 [ASK_ANSWER]", main_md)
            self.assertIn("## Step 8 [ASK_ANSWER]", main_md)
            self.assertIn("HEAD_ASK_MARKER", main_md)
            self.assertIn("TAIL_ASK_MARKER", main_md)
            self.assertIn("[truncated ", main_md)

    def test_spec_mode_gathers_full_chain_excludes_retro_and_linked_specs_and_supports_since_last_retro(self) -> None:
        spec_hub_script = REPO_ROOT / "scripts" / "spec_hub.py"
        old_spec_sess = "01010101-1111-4111-8111-111111111111"
        grill_sess = "11111111-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        detail_sess = "22222222-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        detail_child = "22222222-cccc-4ccc-8ccc-cccccccccccc"
        run1_sess = "33333333-dddd-4ddd-8ddd-dddddddddddd"
        run1_child = "33333333-eeee-4eee-8eee-eeeeeeeeeeee"
        retro1_sess = "44444444-ffff-4fff-8fff-ffffffffffff"
        rework_sess = "55555555-1111-4111-8111-111111111111"
        current_retro_sess = "66666666-2222-4222-8222-222222222222"

        with tempfile.TemporaryDirectory() as td:
            real_home = Path(td)
            prof3_home = real_home / ".agy-profiles" / "3"
            prof2_brain = real_home / ".agy-profiles" / "2" / ".gemini" / "antigravity-cli" / "brain"
            prof3_brain = prof3_home / ".gemini" / "antigravity-cli" / "brain"
            prof3_home.mkdir(parents=True)
            work_dir = real_home / "retro-proj"
            work_dir.mkdir()

            base_env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("AGY_SPEC_ROOT", "ANTIGRAVITY_BRAIN_ROOT", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID")
            }
            base_env["HOME"] = str(prof3_home)

            def _env_for(cid: str, rid: str | None = None) -> dict[str, str]:
                return {**base_env, "ANTIGRAVITY_CONVERSATION_ID": cid, "ANTIGRAVITY_ROOT_CONVERSATION_ID": rid or cid}

            # Create an OLD linked Spec (cross-generation, must NEVER leak into new Spec retro)
            p_old = _run_py(spec_hub_script, "init", "--cwd", str(work_dir), "--slug", "old-gen", env=_env_for(old_spec_sess))
            self.assertEqual(p_old.returncode, 0, p_old.stdout + p_old.stderr)
            old_id = json.loads(p_old.stdout)["spec_id"]
            old_path = json.loads(p_old.stdout)["path"]

            # Create NEW Spec linked to old Spec
            p_new = _run_py(
                spec_hub_script, "init", "--cwd", str(work_dir), "--slug", "new-gen", "--link", old_id, "--rel", "extends", env=_env_for(grill_sess)
            )
            self.assertEqual(p_new.returncode, 0, p_new.stdout + p_new.stderr)
            new_id = json.loads(p_new.stdout)["spec_id"]
            new_path = json.loads(p_new.stdout)["path"]

            # Add detail page, fill substantive body, finalize detail & main spec
            p_det_init = _run_py(spec_hub_script, "detail", "--main", new_id, "--topic", "schema", env=_env_for(grill_sess))
            det_path = Path(json.loads(p_det_init.stdout)["path"])
            d_lines = det_path.read_text(encoding="utf-8").splitlines()
            det_path.write_text(
                "\n".join(d_lines[:4])
                + f"\n## 承接主 Spec 边界\n- 主 Spec: {new_id} ([spec.md](../spec.md))\n"
                + "## 细化场景与行为\n- 锁定字段结构\n",
                encoding="utf-8",
            )
            self.assertEqual(
                _run_py(spec_hub_script, "detail-done", "--ref", f"{new_id}/details/schema", "--note", "schema locked", env=_env_for(detail_sess)).returncode,
                0,
            )
            n_path = Path(new_path)
            n_text = n_path.read_text(encoding="utf-8")
            n_lines = n_text.splitlines()
            n_footer = n_text.split("\n\n---\n## Dev Loop", 1)[1]
            n_path.write_text(
                "\n".join(n_lines[:4])
                + "\n## 背景与痛点\n- 新一代结构升级\n## 期望行为与场景\n- 兼容迁移\n"
                + "\n---\n## Agent 执行契约\n- [ ] 单测通过\n\n---\n## Dev Loop"
                + n_footer,
                encoding="utf-8",
            )
            self.assertEqual(
                _run_py(spec_hub_script, "record", "--ref", new_id, "--stage", "grill", "--status", "ready", env=_env_for(grill_sess)).returncode,
                0,
            )
            # Record run1 -> retro1 -> rework
            self.assertEqual(
                _run_py(spec_hub_script, "record", "--ref", new_id, "--stage", "run", "--reviewed-sha", "12345678", env=_env_for(run1_sess)).returncode,
                0,
            )
            p_r1 = _run_py(
                DIGEST_SCRIPT, "--record-retro", "--spec", new_id, "--note", "first retro", "--cwd", str(work_dir), env=_env_for(retro1_sess)
            )
            self.assertEqual(p_r1.returncode, 0, p_r1.stdout + p_r1.stderr)
            # Confirm retro1_sess was NOT added to line 1 agy-source-sessions
            self.assertNotIn(retro1_sess, json.loads(p_r1.stdout)["source_sessions"])
            _run_py(spec_hub_script, "record", "--ref", new_id, "--stage", "rework", "--note", "post-retro rework", env=_env_for(rework_sess))

            # Place transcripts across BOTH profile 2 and profile 3 to verify multi-profile normalization
            _write_transcript(prof2_brain, old_spec_sess, [{"step_index": 1, "type": "USER_INPUT", "content": "old gen"}])
            _write_transcript(prof2_brain, grill_sess, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading linked old spec for anchor context",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(old_path)}}],
                }
            ])
            _write_transcript(prof3_brain, detail_sess, [
                {"step_index": 1, "type": "GENERIC", "content": "Created the following subagent:\n" + json.dumps({"conversationId": detail_child})}
            ])
            _write_transcript(prof3_brain, detail_child, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": "detail scout"}])
            _write_transcript(prof2_brain, run1_sess, [
                {"step_index": 1, "type": "GENERIC", "content": "Created the following subagent:\n" + json.dumps({"conversationId": run1_child})}
            ])
            _write_transcript(prof2_brain, run1_child, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": "code reviewer"}])
            _write_transcript(prof3_brain, retro1_sess, [{"step_index": 1, "type": "USER_INPUT", "content": "retro1"}])
            # rework_sess reads current spec.md (realistic workflow) -> must NOT resurrect pre-retro sessions under --since-last-retro
            _write_transcript(prof3_brain, rework_sess, [
                {"step_index": 1, "type": "USER_INPUT", "content": "rework round"},
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "content": "Reading current spec.md before rework",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(new_path)}}],
                },
            ])
            _write_transcript(prof3_brain, current_retro_sess, [{"step_index": 1, "type": "USER_INPUT", "content": "current retro"}])

            # 1. Full --spec retro from current_retro_sess
            p_full = _run_py(DIGEST_SCRIPT, "--spec", new_id, "--cwd", str(work_dir), env=_env_for(current_retro_sess))
            self.assertEqual(p_full.returncode, 0, p_full.stdout + p_full.stderr)
            full_data = json.loads(p_full.stdout)
            all_ids = {f["conv_id"] for f in full_data["files"]}
            self.assertEqual(all_ids, {grill_sess, detail_sess, detail_child, run1_sess, run1_child, rework_sess})
            # Strictly excludes old linked Spec, previous retro1, and current retro session
            for forbidden in (old_spec_sess, retro1_sess, current_retro_sess):
                self.assertNotIn(forbidden, all_ids)

            # 2. --since-last-retro gathers only rework_sess (after retro1)
            p_inc = _run_py(
                DIGEST_SCRIPT, "--spec", new_id, "--since-last-retro", "--cwd", str(work_dir), env=_env_for(current_retro_sess)
            )
            self.assertEqual(p_inc.returncode, 0, p_inc.stdout + p_inc.stderr)
            inc_data = json.loads(p_inc.stdout)
            self.assertTrue(inc_data["since_last_retro"])
            self.assertEqual({f["conv_id"] for f in inc_data["files"]}, {rework_sess})

            # 3. Direct retro on detail page is rejected with exit 2 and fix pointing to main Spec ID
            p_det = _run_py(
                DIGEST_SCRIPT, "--spec", f"{new_id}/details/schema", "--cwd", str(work_dir), env=_env_for(current_retro_sess)
            )
            self.assertEqual(p_det.returncode, 2)
            det_err = json.loads(p_det.stdout)
            self.assertIn(new_id, det_err.get("fix", ""))

            # 4. Subagent blocked from --record-retro with explicit code + fix
            p_sub = _run_py(
                DIGEST_SCRIPT,
                "--record-retro",
                "--spec",
                new_id,
                "--note",
                "illegal",
                "--cwd",
                str(work_dir),
                env=_env_for("77777777-3333-4333-8333-333333333333", rid=current_retro_sess),
            )
            self.assertEqual(p_sub.returncode, 2)
            sub_err = json.loads(p_sub.stdout)
            self.assertEqual(sub_err.get("code"), "SUBAGENT_WRITE_FORBIDDEN")
            self.assertTrue(sub_err.get("fix"))

            # 5. --record-retro preserves shipped status and [!SUCCESS] top callout
            _run_py(spec_hub_script, "record", "--ref", new_id, "--stage", "ship", "--shipped", "v1.2.3", env=_env_for(rework_sess))
            p_r2 = _run_py(
                DIGEST_SCRIPT, "--record-retro", "--spec", new_id, "--note", "post-ship retro", "--cwd", str(work_dir), env=_env_for(current_retro_sess)
            )
            self.assertEqual(p_r2.returncode, 0, p_r2.stdout + p_r2.stderr)
            r2_data = json.loads(p_r2.stdout)
            self.assertEqual(r2_data["spec_status"], "shipped")
            self.assertIn("> [!SUCCESS] 已交付", Path(new_path).read_text(encoding="utf-8"))

    def test_zero_legacy_extract_friction_refs(self) -> None:
        legacy_name = "extract_" + "friction.py"
        self.assertFalse((REPO_ROOT / "skills" / "swarm-retro" / "scripts" / legacy_name).exists())
        for path in REPO_ROOT.rglob("*"):
            rel_parts = path.relative_to(REPO_ROOT).parts
            if not path.is_file() or ".git" in rel_parts or "__pycache__" in rel_parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn(legacy_name, text, f"stale reference in {path}")


    def test_v110_fidelity_full_hydration_spec_diff_detail_recognition_and_command_folding(self) -> None:
        main_id = "abababab-1111-4111-8111-111111111111"
        reviewer_a = "cdcdcdcd-2222-4222-8222-222222222222"
        reviewer_b = "efefefef-3333-4333-8333-333333333333"
        missing_full_id = "98989898-4444-4444-8444-444444444444"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            brain = root / "brain"
            out_dir = root / "out"
            spec_dir = root / ".agy-specs" / "demo" / "2027-01-01-sample"
            (spec_dir / "details").mkdir(parents=True)
            spec_file = spec_dir / "spec.md"
            detail_file = spec_dir / "details" / "auth-flow.md"
            spec_file.write_text("# Sample\n", encoding="utf-8")
            detail_file.write_text("# Auth Detail\n", encoding="utf-8")

            long_report_a = (
                "Opening summary of code review.\n"
                + ("filler context line explaining background details.\n" * 40)
                + "- P1-1: critical null guard missing in auth.py:42\n"
                + ("more verbose explanation padding the middle.\n" * 40)
                + "- **裁决**：REJECT\n"
            )
            long_report_b = (
                "Second reviewer message on same step.\n"
                + ("padding text.\n" * 20)
                + "- **裁决**：PASS\n"
            )

            # Truncated transcript.jsonl + sibling transcript_full.jsonl for lazy hydration
            _write_transcript(brain, main_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "Running command and reading detail page three times.",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps(
                                    "PYTHONDONTWRITEBYTECODE=1 python3 "
                                    "/root/.agy-profiles/2/.gemini/config/plugins/agy-dev/skills/swarm-run/scripts/resolve_spec.py "
                                    "--ref 463c109e --token=supersecret123 API_KEY=mysecretkey999"
                                )
                            },
                        },
                        {"name": "read_file", "args": {"Path": json.dumps(str(detail_file))}},
                    ],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": "Showing lines 1-3 of 3\n# Auth Detail\n- mode: v1\n- timeout: 10s",
                },
                {
                    "step_index": 3,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(detail_file))}}],
                },
                {
                    "step_index": 4,
                    "type": "GENERIC",
                    "content": "Showing lines 1-3 of 3\n# Auth Detail\n- mode: v2\n- timeout: 10s",
                },
                {
                    "step_index": 5,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(detail_file))}}],
                },
                {
                    "step_index": 6,
                    "type": "GENERIC",
                    "content": "Showing lines 1-3 of 3\n# Auth Detail\n- mode: v2\n- timeout: 10s",
                },
                {
                    "step_index": 7,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(detail_file)), "StartLine": "1", "EndLine": "2"}}],
                },
                {
                    "step_index": 8,
                    "type": "GENERIC",
                    "content": "Partial read (lines 1-2 of 3)\n# Auth Detail\n- mode: v2",
                },
                # Same step with TWO truncated send_message calls (verify no cross-talk!)
                {
                    "step_index": 9,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {"name": "send_message", "args": {"Recipient": json.dumps(reviewer_a), "Message": '"Opening summary...[truncated'}},
                        {"name": "send_message", "args": {"Recipient": json.dumps(reviewer_b), "Message": '"Second reviewer...[truncated'}},
                    ],
                },
                # Truncated AGENT_MSG hydrated from transcript_full.jsonl
                {
                    "step_index": 10,
                    "type": "SYSTEM_MESSAGE",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] sender={reviewer_a} content=Opening summary...[truncated]\n</SYSTEM_MESSAGE>",
                },
            ])
            # Write full sibling transcript_full.jsonl
            full_log = brain / main_id / ".system_generated" / "logs" / "transcript_full.jsonl"
            full_entries = [
                {
                    "step_index": 9,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {"name": "send_message", "args": {"Recipient": json.dumps(reviewer_a), "Message": json.dumps(long_report_a)}},
                        {"name": "send_message", "args": {"Recipient": json.dumps(reviewer_b), "Message": json.dumps(long_report_b)}},
                    ],
                },
                {
                    "step_index": 10,
                    "type": "SYSTEM_MESSAGE",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] sender={reviewer_a} content={long_report_a}\n</SYSTEM_MESSAGE>",
                },
            ]
            full_log.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in full_entries) + "\n", encoding="utf-8")

            proc = _run_py(
                DIGEST_SCRIPT, "--conversation-id", main_id, "--brain-root", str(brain), "--output-dir", str(out_dir)
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            main_md = Path(json.loads(proc.stdout)["files"][0]["path"]).read_text(encoding="utf-8")

            # 1. Command path folded, --ref retained, sensitive values redacted
            self.assertIn(".../scripts/resolve_spec.py", main_md)
            self.assertIn("--ref 463c109e", main_md)
            self.assertIn("--token=<REDACTED>", main_md)
            self.assertIn("API_KEY=<REDACTED>", main_md)
            self.assertNotIn("supersecret123", main_md)
            self.assertNotIn("mysecretkey999", main_md)

            # 2. Detail file recognized -> line diff on edit (objective "content changed"), [unchanged] on 3rd read, partial read notice
            self.assertIn("content changed", main_md)
            self.assertIn("-- mode: v1", main_md)
            self.assertIn("+- mode: v2", main_md)
            self.assertIn("[unchanged]", main_md)
            self.assertIn("partial read (lines 1-2 of 3), cannot compare", main_md)

            # 3. Hydrated long report preserves BOTH middle P1 finding and tail verdict, with zero cross-talk on same step
            self.assertIn("P1-1: critical null guard missing in auth.py:42", main_md)
            self.assertIn("裁决**：REJECT", main_md)
            self.assertIn("裁决**：PASS", main_md)

            # 4. Missing transcript_full.jsonl explicitly flagged when payload is truncated
            _write_transcript(brain, missing_full_id, [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "finish", "args": {"result": '"Truncated verdict...[truncated'}}],
                }
            ])
            p_miss = _run_py(
                DIGEST_SCRIPT, "--conversation-id", missing_full_id, "--brain-root", str(brain), "--output-dir", str(out_dir)
            )
            self.assertEqual(p_miss.returncode, 0, p_miss.stdout + p_miss.stderr)
            miss_md = Path(json.loads(p_miss.stdout)["files"][0]["path"]).read_text(encoding="utf-8")
            self.assertIn("full_log_missing", miss_md)


if __name__ == "__main__":
    unittest.main()
