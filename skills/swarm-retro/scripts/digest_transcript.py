#!/usr/bin/env python3
"""Read-only structural dehydrator for AGY main and child session transcripts."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

_SHARED_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SHARED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_SCRIPTS))

import spec_hub  # noqa: E402

EXACT_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
SHORT_PREFIX_RE = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f-]{0,27})?$", re.I)
SPEC_OR_CHECKPOINT_NAME_RE = re.compile(r"^(?:spec\.md|.+?-spec\.md|checkpoint\.md)$", re.I)
DISK_SOURCE_SESSIONS_RE = re.compile(r"^\s*<!--\s*agy-source-sessions:\s*([0-9a-f,\s-]+?)\s*-->\s*$", re.I)
READ_SOURCE_SESSIONS_RE = re.compile(
    r"^\s*(?:\d+:\s*)?<!--\s*agy-source-sessions:\s*([0-9a-f,\s-]+?)\s*-->\s*$",
    re.I,
)
READ_LINES_START_ONE_RE = re.compile(r"^(?:Showing lines 1-\d+ of \d+|Partial read \(lines 1-\d+ of \d+\))")
SENDER_RE = re.compile(
    r"\[Message\][^\n]*?\bsender=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9a-f-/])",
    re.I,
)
WORKFLOW_TASK_HEADER_RE = re.compile(
    r"^\s*(?:<SYSTEM_MESSAGE>\s*)?\[Message\][^\n]*?\bsender=[^\s/]+/task-\d+\b[^\n]*?\bcontent="
    r'Task id "[^\n"]+" finished with result:\s*',
    re.I,
)
TRUNCATION_PREVIEW_HEAD_RE = re.compile(
    r"^The tool's output was truncated[^\n]*\n+(?:Here is a preview[^\n]*:\n+)?",
    re.I,
)
DURATION_LINE_RE = re.compile(r"^Duration:\s*[^\n]*\n+", re.I)
WORKFLOW_SUMMARY_HEAD_RE = re.compile(
    r'^Workflow(?:\s+"[^\n]*")?\s+(?:completed|failed|stopped|cancelled|canceled|timed[_ ]out)(?:[.:]|\s|$)',
    re.I,
)
WORKFLOW_AGENT_RE = re.compile(
    r"^\s*-\s+\[agent:[^\]\s]+\][^\n]*:\s*"
    r"(?:done|error|failed|cancelled|canceled|timeout|timed[_ ]out|stopped)\s+"
    r"\(([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\)(?:\s*:|\s*$)",
    re.I | re.M,
)
AGENT_MESSAGE_RE = re.compile(r"\[Message\][^\n]*?\bcontent=(.*)", re.S)
SYS_BOILERPLATE_RE = re.compile(
    r"^The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*\n*",
    re.I,
)
TIMESTAMP_LINE_RE = re.compile(r"^(?:Created At|Completed At):\s*[^\n]*\n?", re.M)
FILE_OR_SEARCH_HEAD_RE = re.compile(
    r"^(?:Showing lines \d+-\d+ of \d+|Partial read \(lines \d+-\d+ of \d+\)|## Query \d+ \[[^\]]+\])"
)
ASK_ANSWER_HEAD_RE = re.compile(r"^(?:(?i:Duration):[ \t]*[^\r\n]*(?:\r?\n)+)?A1:(?:[ \t]|\r?\n|$)")
CMD_EXIT_RE = re.compile(r"(?:^|\n)(?:Command exited with code (\d+)|\[FAIL \(exit (\d+)\)\])")
STRUCTURAL_FAIL_RE = re.compile(
    r"(?:^|\n)(?:"
    r"Checks:\s*\d+/\d+\s+passed,\s*[1-9]\d*\s+failed\b"
    r"|(?:VERIFY\s+FAIL|(?:Verify|Verification)\b[^\n]*(?:failed|exit(?:ed)?\s+(?:with\s+code\s+)?[1-9]))"
    r"|Encountered error\b"
    r"|Error executing tool\b"
    r"|Tool call failed\b"
    r")",
    re.I,
)

SEND_MSG_TOOLS = {"send_message", "post_message", "swarm_post"}
BRAIN_SUBDIRS = ("antigravity", "antigravity-cli", "antigravity-ide")
SUBAGENT_MARKER = "Created the following subagent:"
ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[PX^_][^\x1b]*\x1b\\"
    r"|\x1b[ -/]+[@-~]"
    r"|\x1b[@-Z\\^_]"
)
CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MAX_USER_CHARS = 1500
MAX_PLANNER_CHARS = 1500
MAX_AGENT_MSG_CHARS = 1500
MAX_SYS_NOTICE_CHARS = 600
MAX_ERROR_CHARS = 1200
MAX_STUB_CHARS = 180


def _candidate_brain_dirs(brain_root: Path | None, home: Path | None = None) -> list[Path]:
    """Build ordered candidate brain roots across default and multi-profile AGY installs."""
    return spec_hub.candidate_brain_dirs(brain_root=brain_root, home=home)


def find_transcript(conv_id: str, brain_root: Path | None, home: Path | None = None) -> Path | None:
    """Locate transcript.jsonl for a conversation under brain_root or discovered profile dirs."""
    for root in _candidate_brain_dirs(brain_root, home=home):
        p = root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        if p.is_file():
            return p
    return None


def resolve_conversation(
    ref: str,
    brain_root: Path | None,
    home: Path | None = None,
) -> tuple[str | None, Path | None, dict[str, object] | None]:
    """Resolve an 8-char short code or full UUID to (conv_id, transcript_path, error_payload)."""
    cleaned = re.sub(r"^Retro:\s*", "", ref.strip(), flags=re.I).strip().lower()
    if not cleaned:
        return None, None, {
            "error": "missing --conversation-id or ANTIGRAVITY_CONVERSATION_ID",
            "fix": "Pass --conversation-id <8-char-short-code-or-uuid> or set ANTIGRAVITY_CONVERSATION_ID.",
            "candidates": [],
        }

    if EXACT_UUID_RE.match(cleaned):
        found = find_transcript(cleaned, brain_root, home=home)
        if found:
            return cleaned, found, None
        return None, None, {
            "error": "transcript not found",
            "fix": "Verify --conversation-id or pass --brain-root <path-to-brain-dir> pointing to the AGY profile brain directory.",
            "conversation_id": cleaned,
            "candidates": [],
        }

    if not SHORT_PREFIX_RE.match(cleaned):
        return None, None, {
            "error": f"invalid conversation reference: '{cleaned}'",
            "fix": "Pass at least an 8-char lowercase hex short code or a full UUID.",
            "conversation_id": cleaned,
            "candidates": [],
        }

    matches: dict[str, Path] = {}
    for root in _candidate_brain_dirs(brain_root, home=home):
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            name_low = child.name.lower()
            if EXACT_UUID_RE.match(name_low) and name_low.startswith(cleaned) and name_low not in matches:
                tp = child / ".system_generated" / "logs" / "transcript.jsonl"
                if tp.is_file():
                    matches[name_low] = tp

    if len(matches) == 1:
        full_id, tp = next(iter(matches.items()))
        return full_id, tp, None
    if len(matches) > 1:
        return None, None, {
            "error": f"ambiguous short code '{cleaned}' matched {len(matches)} sessions",
            "fix": "Pass a longer UUID prefix or full UUID from candidates to disambiguate.",
            "conversation_id": cleaned,
            "candidates": sorted(matches.keys()),
        }
    return None, None, {
        "error": "transcript not found",
        "fix": "Verify --conversation-id (8-char short code or full UUID) or pass --brain-root <path-to-brain-dir>.",
        "conversation_id": cleaned,
        "candidates": [],
    }


def _extract_source_sessions_from_lines(lines: list[str], pattern: re.Pattern[str]) -> set[str]:
    """Extract valid UUIDs from the leading agy-source-sessions HTML comment in the first 3 lines."""
    found: set[str] = set()
    for line in lines[:3]:
        m = pattern.match(line)
        if not m:
            continue
        for token in m.group(1).split(","):
            cand = token.strip().lower()
            if _is_uuid(cand):
                found.add(cand)
        break
    return found


def _extract_source_sessions_from_file(path: Path) -> set[str]:
    """Read the first 3 lines of an existing spec/checkpoint file for agy-source-sessions."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    except OSError:
        return set()
    return _extract_source_sessions_from_lines(lines, DISK_SOURCE_SESSIONS_RE)


def _is_spec_or_checkpoint_path(raw_path: str) -> bool:
    """Return True only when the path basename is spec.md, <slug>-spec.md, or checkpoint.md."""
    clean = raw_path.strip().replace("\\", "/")
    if not clean:
        return False
    basename = clean.rsplit("/", 1)[-1]
    return bool(SPEC_OR_CHECKPOINT_NAME_RE.match(basename))


def _sanitize_text(text: str) -> str:
    """Strip terminal ANSI escape sequences and non-whitespace ASCII control characters."""
    if not text:
        return text
    return CTRL_CHAR_RE.sub("", ANSI_ESCAPE_RE.sub("", text))


def _decode_tool_text(val: object) -> str:
    """Unwrap JSON-encoded string arguments from tool_calls (including truncated ones)."""
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if s.startswith('"'):
        if len(s) >= 2 and s.endswith('"'):
            try:
                decoded = json.loads(s)
                if isinstance(decoded, str):
                    return _sanitize_text(decoded)
            except json.JSONDecodeError:
                pass
        return _sanitize_text(s[1:].replace("\\n", "\n").replace('\\"', '"'))
    return _sanitize_text(val)


def _strip_timestamps(text: str) -> str:
    """Remove leading Created At / Completed At metadata lines from tool outputs."""
    rest = text
    while True:
        m = TIMESTAMP_LINE_RE.match(rest)
        if not m:
            break
        rest = rest[m.end():]
    return rest


def _truncate_head_tail(text: str, limit: int) -> str:
    """Bound text to limit chars by preserving head and tail segments."""
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    if limit < 80:
        return clean[:limit]
    head_len = int(limit * 0.65)
    tail_len = max(20, limit - head_len - 32)
    omitted = len(clean) - head_len - tail_len
    return f"{clean[:head_len].rstrip()}\n...[truncated {omitted} chars]...\n{clean[-tail_len:].lstrip()}"


def _is_uuid(val: object) -> bool:
    return isinstance(val, str) and bool(EXACT_UUID_RE.match(val.strip()))


def _collect_uuids_from_value(val: object, out: set[str], require_added_status: bool) -> None:
    """Collect conversation_id / conversationId UUIDs from structured swarm/subagent JSON."""
    if isinstance(val, list):
        for item in val:
            _collect_uuids_from_value(item, out, require_added_status)
        return
    if not isinstance(val, dict):
        return
    is_added = str(val.get("status") or "").strip().lower() == "added"
    active = is_added or not require_added_status
    if active:
        for key in ("conversation_id", "conversationId"):
            cand = val.get(key)
            if _is_uuid(cand):
                out.add(str(cand).strip().lower())
    for nested in val.values():
        if isinstance(nested, (dict, list)):
            _collect_uuids_from_value(nested, out, require_added_status=not active)


def _decode_json_prefix(text: str) -> object | None:
    """Parse the first JSON object or array starting at offset 0 of text."""
    s = text.lstrip()
    if not s or s[0] not in "{[":
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(s, 0)
        return obj
    except json.JSONDecodeError:
        return None


def _extract_workflow_agent_ids(text: str, out: set[str]) -> None:
    """Extract workflow child UUIDs only when text starts with a real run_workflow header."""
    rest = TRUNCATION_PREVIEW_HEAD_RE.sub("", text.lstrip(), count=1).lstrip()
    rest = DURATION_LINE_RE.sub("", rest, count=1).lstrip()
    m_head = WORKFLOW_SUMMARY_HEAD_RE.match(rest)
    if not m_head:
        return
    for m in WORKFLOW_AGENT_RE.finditer(rest[m_head.end():]):
        out.add(m.group(1).lower())


def _extract_child_ids_from_entry(obj: dict) -> set[str]:
    """Extract child conversation IDs strictly from structured AGY collaboration events."""
    found: set[str] = set()
    entry_type = str(obj.get("type") or "")
    content = str(obj.get("content") or "")

    if entry_type == "SYSTEM_MESSAGE":
        for m in SENDER_RE.finditer(content):
            found.add(m.group(1).lower())
        cleaned = SYS_BOILERPLATE_RE.sub("", content).lstrip()
        m_task = WORKFLOW_TASK_HEADER_RE.match(cleaned)
        if m_task:
            _extract_workflow_agent_ids(cleaned[m_task.end():], found)
        return found

    if entry_type == "PLANNER_RESPONSE" and isinstance(obj.get("tool_calls"), list):
        for tc in obj["tool_calls"]:
            if not isinstance(tc, dict) or tc.get("name") not in SEND_MSG_TOOLS:
                continue
            args = tc.get("args")
            if isinstance(args, dict):
                for key in ("Recipient", "recipient"):
                    cand = _decode_tool_text(args.get(key))
                    if _is_uuid(cand):
                        found.add(cand.strip().lower())
        return found

    if entry_type == "GENERIC" and obj.get("exit_code") is None:
        body = _strip_timestamps(content).lstrip()
        if not body or FILE_OR_SEARCH_HEAD_RE.match(body):
            return found
        if body.startswith(SUBAGENT_MARKER):
            payload = _decode_json_prefix(body[len(SUBAGENT_MARKER):])
            if payload is not None:
                _collect_uuids_from_value(payload, found, require_added_status=False)
        elif body[0] in "{[":
            payload = _decode_json_prefix(body)
            if payload is not None:
                _collect_uuids_from_value(payload, found, require_added_status=True)
        else:
            _extract_workflow_agent_ids(body, found)
    return found


def _compact_path(raw_path: str, max_len: int = 72) -> str:
    """Keep a readable short file path without bloating digest size."""
    clean = raw_path.strip().replace("\\", "/")
    if len(clean) <= max_len:
        return clean
    parts = [p for p in clean.split("/") if p]
    if len(parts) >= 3:
        tail = ".../" + "/".join(parts[-3:])
        if len(tail) <= max_len:
            return tail
    return "..." + clean[-(max_len - 3):]


def _extract_arg_items(
    raw_val: object,
    keys: tuple[str, ...],
    *,
    is_path: bool = False,
    max_items: int = 4,
    max_chars: int = 120,
) -> str:
    """Extract compact item labels from a JSON array tool arg (with truncated-JSON fallback)."""
    items: list[str] = []
    parsed: object | None = None
    if isinstance(raw_val, list):
        parsed = raw_val
    elif isinstance(raw_val, str) and raw_val.strip():
        try:
            parsed = json.loads(raw_val.strip())
        except json.JSONDecodeError:
            parsed = None

    if isinstance(parsed, list):
        for entry in parsed:
            if not isinstance(entry, dict):
                continue
            for key in keys:
                v = entry.get(key)
                if isinstance(v, str) and v.strip():
                    items.append(_sanitize_text(v.strip()))
                    break
    elif isinstance(raw_val, str) and raw_val.strip():
        key_pat = "|".join(re.escape(k) for k in keys)
        for m in re.finditer(rf'"(?:{key_pat})"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_val):
            try:
                val = json.loads(f'"{m.group(1)}"')
            except json.JSONDecodeError:
                val = m.group(1)
            if isinstance(val, str) and val.strip():
                items.append(_sanitize_text(val.strip()))

    dedup: list[str] = []
    seen: set[str] = set()
    for item in items:
        one = " ".join(item.split())
        fmt = _compact_path(one, 44) if is_path else one[:44]
        if fmt and fmt not in seen:
            seen.add(fmt)
            dedup.append(fmt)
    if not dedup:
        return ""
    shown = dedup[:max_items]
    suffix = f" (+{len(dedup) - max_items})" if len(dedup) > max_items else ""
    joined = ", ".join(shown) + suffix
    return joined[:max_chars]


def _summarize_tool_calls(tool_calls: list) -> tuple[list[str], list[str]]:
    """Return (tool_tags, agent_messages) without bulky tool arguments."""
    tags: list[str] = []
    messages: list[str] = []
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "unknown")
        args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
        if name == "run_command":
            cmd = _decode_tool_text(args.get("CommandLine") or args.get("command") or "")
            cmd_one_line = " ".join(cmd.split())
            tags.append(f"{name}({cmd_one_line[:120]})" if cmd_one_line else name)
        elif name == "read_file":
            path = _decode_tool_text(args.get("Path") or args.get("path") or "")
            start = _decode_tool_text(args.get("StartLine") or args.get("start_line") or "").strip()
            end = _decode_tool_text(args.get("EndLine") or args.get("end_line") or "").strip()
            if path:
                loc = _compact_path(path)
                if start or end:
                    loc = f"{loc}:{start or ''}-{end or ''}"
                tags.append(f"{name}({loc})")
            else:
                tags.append(name)
        elif name in ("edit_file", "write_file"):
            path = _decode_tool_text(args.get("Path") or args.get("path") or "")
            tags.append(f"{name}({_compact_path(path)})" if path else name)
        elif name == "mcp_agy-fast_fast_apply_edits":
            detail = _extract_arg_items(args.get("edits"), ("path",), is_path=True)
            if not detail:
                detail = " ".join(_decode_tool_text(args.get("toolSummary") or "").split())[:100]
            tags.append(f"{name}({detail})" if detail else name)
        elif name == "mcp_agy-fast_fast_run_checks":
            detail = _extract_arg_items(args.get("commands"), ("name", "command"), is_path=False, max_items=6)
            if not detail:
                detail = " ".join(_decode_tool_text(args.get("toolSummary") or "").split())[:100]
            tags.append(f"{name}({detail})" if detail else name)
        elif name == "mcp_agy-fast_fast_batch_search":
            detail = " ".join(_decode_tool_text(args.get("toolSummary") or "").split())[:100]
            if not detail:
                detail = _extract_arg_items(args.get("queries"), ("pattern",), is_path=False)
            tags.append(f"{name}({detail})" if detail else name)
        elif name == "run_workflow":
            desc = " ".join(_decode_tool_text(args.get("Description") or "").split())
            if not desc:
                sp = _decode_tool_text(args.get("ScriptPath") or "")
                desc = _compact_path(sp) if sp else ""
            tags.append(f"{name}({desc[:100]})" if desc else name)
        elif name == "swarm":
            action = _decode_tool_text(args.get("action") or "")
            wname = _decode_tool_text(args.get("name") or "")
            detail = " ".join(p for p in (action, wname) if p)
            tags.append(f"{name}({detail})" if detail else name)
        elif name == "invoke_subagent":
            role = _decode_tool_text(args.get("Role") or args.get("TypeName") or "")
            tags.append(f"{name}({role})" if role else name)
        elif name == "ask_question":
            detail = _extract_arg_items(
                args.get("questions"),
                ("question",),
                is_path=False,
                max_items=4,
                max_chars=180,
            )
            tags.append(f"{name}({detail})" if detail else name)
        elif name == "finish":
            raw_res = args.get("result")
            if raw_res is None:
                res_text = _sanitize_text(json.dumps(args, ensure_ascii=False)) if args else ""
            elif isinstance(raw_res, str):
                res_text = _decode_tool_text(raw_res)
            else:
                res_text = _sanitize_text(json.dumps(raw_res, ensure_ascii=False))
            tags.append(name)
            if res_text.strip():
                messages.append(f"[finish]\n{_truncate_head_tail(res_text, MAX_AGENT_MSG_CHARS)}")
        elif name in SEND_MSG_TOOLS:
            recip = _decode_tool_text(args.get("Recipient") or args.get("recipient") or "")
            msg = _decode_tool_text(args.get("Message") or args.get("message") or "")
            short_recip = recip[:8] if recip else ""
            tags.append(f"{name}->{short_recip}" if short_recip else name)
            if msg.strip():
                messages.append(f"[{name} -> {recip or 'unknown'}]\n{_truncate_head_tail(msg, MAX_AGENT_MSG_CHARS)}")
        else:
            tags.append(name)
    return tags, messages


def _format_entry(obj: dict) -> str | None:
    """Convert one transcript JSONL entry into a compact structural Markdown block."""
    step = obj.get("step_index")
    step_label = f"Step {step}" if step is not None else "Step ?"
    entry_type = str(obj.get("type") or "UNKNOWN")
    content = _sanitize_text(str(obj.get("content") or ""))

    if entry_type == "USER_INPUT":
        text = _truncate_head_tail(content, MAX_USER_CHARS)
        return f"## {step_label} [USER]\n{text}" if text else None

    if entry_type == "SYSTEM_MESSAGE":
        m_msg = AGENT_MESSAGE_RE.search(content)
        if m_msg:
            m_sender = SENDER_RE.search(content)
            sender = f" from={m_sender.group(1)[:8]}" if m_sender else ""
            body = m_msg.group(1).replace("</SYSTEM_MESSAGE>", "").strip()
            return f"## {step_label} [AGENT_MSG{sender}]\n{_truncate_head_tail(body, MAX_AGENT_MSG_CHARS)}"
        cleaned = SYS_BOILERPLATE_RE.sub("", content)
        cleaned = cleaned.replace("<SYSTEM_MESSAGE>", "").replace("</SYSTEM_MESSAGE>", "").strip()
        if not cleaned:
            return None
        return f"## {step_label} [SYSTEM]\n{_truncate_head_tail(cleaned, MAX_SYS_NOTICE_CHARS)}"

    if entry_type == "PLANNER_RESPONSE":
        visible = _truncate_head_tail(content, MAX_PLANNER_CHARS) if content.strip() else ""
        tool_calls = obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []
        tags, sent_msgs = _summarize_tool_calls(tool_calls)
        parts: list[str] = []
        if visible:
            parts.append(visible)
        if tags:
            parts.append("tools: " + ", ".join(tags))
        parts.extend(sent_msgs)
        if not parts:
            return None
        return f"## {step_label} [ASSISTANT]\n" + "\n".join(parts)

    # GENERIC / COMMAND / TOOL / other tool results
    body = _strip_timestamps(content).strip()
    status = str(obj.get("status") or "").upper()
    error = _sanitize_text(str(obj.get("error") or "")).strip()
    exit_code = obj.get("exit_code")
    is_file_or_search = bool(FILE_OR_SEARCH_HEAD_RE.match(body))
    is_ask_answer = (
        entry_type == "GENERIC"
        and exit_code is None
        and not is_file_or_search
        and bool(ASK_ANSWER_HEAD_RE.match(body))
    )

    if exit_code is None and not is_file_or_search and not is_ask_answer:
        m_exit = CMD_EXIT_RE.search(body)
        if m_exit:
            exit_code = int(m_exit.group(1) or m_exit.group(2))

    has_nonzero_exit = isinstance(exit_code, int) and exit_code != 0
    has_bad_status = bool(status) and status not in ("DONE", "OK", "RUNNING")
    has_struct_fail = not is_file_or_search and not is_ask_answer and bool(STRUCTURAL_FAIL_RE.search(body))

    if error or has_nonzero_exit or has_bad_status or has_struct_fail:
        meta: list[str] = [entry_type, "ERROR"]
        if has_bad_status:
            meta.append(f"status={status}")
        if exit_code is not None:
            meta.append(f"exit={exit_code}")
        lines = [f"## {step_label} [{' '.join(meta)}]"]
        if error:
            lines.append(f"error: {_truncate_head_tail(error, 400)}")
        if body:
            lines.append(_truncate_head_tail(body, MAX_ERROR_CHARS))
        return "\n".join(lines)

    if not body:
        return None
    if is_ask_answer:
        return f"## {step_label} [ASK_ANSWER]\n{_truncate_head_tail(body, MAX_USER_CHARS)}"
    if len(body) <= MAX_STUB_CHARS:
        one_line = " ".join(body.split())
        return f"- {step_label} [{entry_type}]: {one_line}"
    first_line = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
    preview = first_line[:100]
    omitted = len(body)
    return f"- {step_label} [{entry_type}]: {preview} ... [omitted {omitted} chars]"


def _is_allowed_spec_read(raw_path: str, allowed_spec_path: Path | None) -> bool:
    """In --spec mode, allow checkpoint.md, exact current spec.md, or its details/*.md, never peer Specs."""
    if not _is_spec_or_checkpoint_path(raw_path):
        return False
    if allowed_spec_path is None:
        return True
    clean = raw_path.strip().replace("\\", "/")
    basename = clean.rsplit("/", 1)[-1].lower()
    if basename == "checkpoint.md":
        return True
    try:
        resolved = Path(raw_path).expanduser().resolve()
        target_spec = allowed_spec_path.resolve()
        if resolved == target_spec:
            return True
        details_dir = (target_spec.parent / "details").resolve()
        resolved.relative_to(details_dir)
        return True
    except (ValueError, OSError):
        return False


def digest_transcript(
    path: Path,
    conv_id: str,
    role: str,
    *,
    allowed_spec_path: Path | None = None,
) -> tuple[str, int, set[str], set[str]]:
    """Dehydrate one transcript.jsonl into compact Markdown and return (digest, steps, child_ids, upstream_ids)."""
    blocks: list[str] = [f"# Session Digest ({role}: {conv_id})"]
    child_ids: set[str] = set()
    upstream_ids: set[str] = set()
    pending_spec_read = False
    steps = 0
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        steps += 1
        child_ids.update(_extract_child_ids_from_entry(obj))

        entry_type = str(obj.get("type") or "")
        if entry_type == "PLANNER_RESPONSE" and isinstance(obj.get("tool_calls"), list):
            has_missing_spec_read = False
            has_other_read = False
            for tc in obj["tool_calls"]:
                if not isinstance(tc, dict) or tc.get("name") != "read_file":
                    continue
                args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                raw_path = _decode_tool_text(args.get("Path") or args.get("path") or "").strip()
                if not raw_path:
                    continue
                if _is_allowed_spec_read(raw_path, allowed_spec_path):
                    p = Path(raw_path).expanduser()
                    if p.is_file():
                        upstream_ids.update(_extract_source_sessions_from_file(p))
                    else:
                        has_missing_spec_read = True
                else:
                    has_other_read = True
            pending_spec_read = has_missing_spec_read and not has_other_read
        elif entry_type == "GENERIC" and pending_spec_read:
            body = _strip_timestamps(_sanitize_text(str(obj.get("content") or ""))).lstrip()
            if READ_LINES_START_ONE_RE.match(body):
                body_lines = body.splitlines()[1:4]
                upstream_ids.update(_extract_source_sessions_from_lines(body_lines, READ_SOURCE_SESSIONS_RE))
            pending_spec_read = False
        else:
            pending_spec_read = False

        block = _format_entry(obj)
        if block:
            blocks.append(block)
    return _sanitize_text("\n\n".join(blocks) + "\n"), steps, child_ids, upstream_ids


def _make_filename(role: str, conv_id: str, used_names: set[str]) -> str:
    """Build collision-free per-session digest filename."""
    short = f"{role}-{conv_id[:8]}.md"
    if short not in used_names:
        used_names.add(short)
        return short
    full = f"{role}-{conv_id}.md"
    used_names.add(full)
    return full


def _fail(error: str, fix: str, **extra: object) -> int:
    payload: dict[str, object] = {"error": error, "fix": fix, **extra}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def _parse_extra_ids(
    raw_extra_ids: str,
    actual_root: Path | None,
    brain_root: Path | None,
) -> tuple[set[str] | None, dict[str, object] | None]:
    extra: set[str] = set()
    for raw_extra in (x.strip() for x in raw_extra_ids.split(",") if x.strip()):
        if EXACT_UUID_RE.match(raw_extra):
            extra.add(raw_extra.lower())
            continue
        ex_id, _, ex_err = resolve_conversation(raw_extra, actual_root)
        if ex_err is not None and brain_root is None:
            ex_id, _, ex_err = resolve_conversation(raw_extra, None)
        if ex_err is not None or not ex_id:
            return None, ex_err or {"error": f"extra id not found: {raw_extra}", "fix": "Verify --extra-ids."}
        extra.add(ex_id)
    return extra, None


def _run_spec_mode(args: argparse.Namespace, brain_root: Path | None, spec_root: Path | None) -> int:
    cwd = Path(args.cwd)
    spec_info, spec_err = spec_hub.resolve_spec(
        args.spec,
        spec_root=spec_root,
        brain_root=brain_root,
        cwd=cwd,
    )
    if spec_err is not None or spec_info is None:
        err = spec_err or {"error": f"spec not found: {args.spec}", "fix": "Verify --spec reference."}
        extra_err = {k: v for k, v in err.items() if k not in ("error", "fix")}
        return _fail(str(err["error"]), str(err["fix"]), **extra_err)

    if spec_info.get("kind") == "detail":
        main_id = str(spec_info.get("main_spec_id") or "")
        return _fail(
            f"cannot run retro directly on detail page '{args.spec}'",
            f"Run retro on the main Spec instead: --spec {main_id}" if main_id else "Run retro on the main Spec ID.",
        )

    current_env_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip().lower()
    collected = spec_hub.collect_spec_retro_sessions(
        spec_info,
        since_last_retro=bool(args.since_last_retro),
        current_session_id=current_env_id,
    )
    spec_sessions: list[str] = list(collected["session_ids"])
    excluded_retro_ids: set[str] = set(collected["excluded_retro_ids"])
    excluded_pre_retro_ids: set[str] = set(collected.get("excluded_pre_retro_ids", []))

    extra, ex_err = _parse_extra_ids(args.extra_ids, brain_root, brain_root)
    if ex_err is not None or extra is None:
        err = ex_err or {"error": "invalid --extra-ids", "fix": "Verify --extra-ids."}
        extra_err = {k: v for k, v in err.items() if k not in ("error", "fix")}
        return _fail(str(err["error"]), str(err["fix"]), **extra_err)

    ordered_targets: list[str] = list(spec_sessions)
    for ex_id in sorted(extra):
        if ex_id not in excluded_retro_ids and ex_id not in ordered_targets:
            ordered_targets.append(ex_id)

    found_targets: list[tuple[str, Path]] = []
    missing_ids: list[str] = []
    for sid in ordered_targets:
        tp = find_transcript(sid, brain_root)
        if tp is not None:
            found_targets.append((sid, tp))
        else:
            missing_ids.append(sid)

    if not found_targets:
        return _fail(
            f"no transcripts found for Spec '{spec_info.get('spec_id') or args.spec}'",
            "Verify --brain-root or ensure at least one non-retro session signed on this Spec has a local transcript.jsonl.",
            spec_id=spec_info.get("spec_id", ""),
            missing_session_ids=missing_ids,
            excluded_retro_ids=sorted(excluded_retro_ids),
        )

    primary_id, primary_path = found_targets[-1]
    earlier_targets = found_targets[:-1]
    actual_root = primary_path.parents[3]
    if args.output_dir.strip():
        out_dir = Path(args.output_dir).expanduser().resolve()
    elif current_env_id and EXACT_UUID_RE.match(current_env_id):
        cur_tp = find_transcript(current_env_id, brain_root)
        cur_root = cur_tp.parents[3] if cur_tp is not None else actual_root
        out_dir = cur_root / current_env_id / "scratch" / "retro-digest"
    else:
        out_dir = actual_root / primary_id / "scratch" / "retro-digest"
    out_dir.mkdir(parents=True, exist_ok=True)

    allowed_spec_path = Path(str(spec_info["path"])).resolve()
    visited: set[str] = set(excluded_retro_ids) | set(excluded_pre_retro_ids) | {sid for sid, _ in found_targets}
    discovered_children: set[str] = set()
    checkpoint_upstreams: set[str] = set()

    main_digest, main_steps, main_children, main_up = digest_transcript(
        primary_path, primary_id, role="main", allowed_spec_path=allowed_spec_path
    )
    discovered_children.update(main_children)
    checkpoint_upstreams.update(main_up)

    upstream_records: list[tuple[str, Path, str, int]] = []
    for uid, up in earlier_targets:
        udigest, usteps, uchildren, uup = digest_transcript(
            up, uid, role="upstream", allowed_spec_path=allowed_spec_path
        )
        upstream_records.append((uid, up, udigest, usteps))
        discovered_children.update(uchildren)
        checkpoint_upstreams.update(uup)

    up_pending = sorted(checkpoint_upstreams - visited)
    while up_pending:
        uid = up_pending.pop(0)
        if uid in visited:
            continue
        visited.add(uid)
        up = find_transcript(uid, actual_root) or (find_transcript(uid, None) if brain_root is None else None)
        if not up:
            continue
        udigest, usteps, uchildren, uup = digest_transcript(
            up, uid, role="upstream", allowed_spec_path=allowed_spec_path
        )
        upstream_records.append((uid, up, udigest, usteps))
        discovered_children.update(uchildren)
        for earlier in sorted(uup - visited):
            if earlier not in up_pending:
                up_pending.append(earlier)

    child_pending = sorted(discovered_children - visited)
    child_records: list[tuple[str, Path, str, int]] = []
    while child_pending:
        cid = child_pending.pop(0)
        if cid in visited:
            continue
        visited.add(cid)
        cp = find_transcript(cid, actual_root) or (find_transcript(cid, None) if brain_root is None else None)
        if not cp:
            continue
        cdigest, csteps, cchildren, _ = digest_transcript(
            cp, cid, role="child", allowed_spec_path=allowed_spec_path
        )
        child_records.append((cid, cp, cdigest, csteps))
        for grand in sorted(cchildren - visited):
            if grand not in child_pending:
                child_pending.append(grand)

    upstream_records.sort(key=lambda item: item[0])
    child_records.sort(key=lambda item: item[0])
    used_names: set[str] = set()
    files_meta: list[dict[str, object]] = []

    def _write_one(role: str, cid: str, src_path: Path, digest_text: str, steps: int) -> None:
        fname = _make_filename(role, cid, used_names)
        dest = out_dir / fname
        dest.write_text(digest_text, encoding="utf-8")
        files_meta.append({
            "role": role,
            "conv_id": cid,
            "steps": steps,
            "raw_bytes": src_path.stat().st_size,
            "digest_bytes": len(digest_text.encode("utf-8")),
            "path": str(dest),
        })

    _write_one("main", primary_id, primary_path, main_digest, main_steps)
    for uid, up, udigest, usteps in upstream_records:
        _write_one("upstream", uid, up, udigest, usteps)
    for cid, cp, cdigest, csteps in child_records:
        _write_one("child", cid, cp, cdigest, csteps)

    out = {
        "spec_id": spec_info.get("spec_id", ""),
        "spec_path": spec_info.get("path", ""),
        "spec_session_ids": [sid for sid, _ in found_targets],
        "missing_session_ids": missing_ids,
        "excluded_retro_ids": sorted(excluded_retro_ids),
        "since_last_retro": bool(collected["since_last_retro"]),
        "conversation_id": primary_id,
        "brain_root": str(actual_root),
        "output_dir": str(out_dir),
        "upstream_ids": [item[0] for item in upstream_records],
        "child_ids": [item[0] for item in child_records],
        "total_raw_bytes": sum(int(item["raw_bytes"]) for item in files_meta),
        "total_digest_bytes": sum(int(item["digest_bytes"]) for item in files_meta),
        "files": files_meta,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    """CLI entrypoint for dehydrating main and structured child session transcripts."""
    ap = argparse.ArgumentParser(
        description=(
            "Dehydrate AGY main and child session transcripts into compact per-session digests "
            "(supports --conversation-id or --spec <ref>, plus --record-retro writeback)."
        )
    )
    ap.add_argument("--conversation-id", default="", help="Target session 8-char short code or UUID.")
    ap.add_argument("--spec", default="", help="Spec ref (8-char ID, slug, or path) to gather all non-retro sessions.")
    ap.add_argument(
        "--since-last-retro",
        action="store_true",
        help="With --spec, gather only non-retro sessions recorded after the last [retro] entry.",
    )
    ap.add_argument("--spec-root", default="", help="Optional explicit centralized Spec root directory.")
    ap.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    ap.add_argument("--brain-root", default="")
    ap.add_argument("--extra-ids", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument(
        "--record-retro",
        action="store_true",
        help="Record retro summary back to --spec (stage=retro) and exit.",
    )
    ap.add_argument("--note", default="", help="Concise retro summary note for --record-retro.")
    ap.add_argument("--session-id", default="", help="Override current conversation UUID for --record-retro.")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    brain_root = Path(args.brain_root).expanduser() if args.brain_root.strip() else None
    spec_root = Path(args.spec_root).expanduser() if args.spec_root.strip() else None

    if args.record_retro:
        if not args.spec.strip():
            return _fail(
                "missing --spec for --record-retro",
                "Pass --spec <8-char-id-or-path> alongside --record-retro.",
            )
        rec_res, rec_err = spec_hub.record_entry(
            ref=args.spec,
            stage="retro",
            note=args.note,
            session_id=args.session_id.strip() or None,
            spec_root=spec_root,
            brain_root=brain_root,
            cwd=Path(args.cwd),
        )
        if rec_err is not None:
            extra_err = {k: v for k, v in rec_err.items() if k not in ("error", "fix")}
            return _fail(str(rec_err["error"]), str(rec_err["fix"]), **extra_err)
        print(json.dumps(rec_res, ensure_ascii=False, indent=2))
        return 0

    if args.spec.strip():
        return _run_spec_mode(args, brain_root=brain_root, spec_root=spec_root)

    conv_id = args.conversation_id.strip() or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if not conv_id:
        return _fail(
            "missing --conversation-id, --spec, or ANTIGRAVITY_CONVERSATION_ID",
            "Pass --spec <spec-ref>, --conversation-id <8-char-short-code-or-uuid>, or set ANTIGRAVITY_CONVERSATION_ID.",
        )

    resolved_id, main_path, err = resolve_conversation(conv_id, brain_root)
    if err is not None or not resolved_id or not main_path:
        err = err or {"error": "transcript not found", "fix": "Verify --conversation-id.", "candidates": []}
        extra_err = {k: v for k, v in err.items() if k not in ("error", "fix")}
        return _fail(str(err["error"]), str(err["fix"]), **extra_err)

    conv_id = resolved_id
    actual_root = main_path.parents[3]
    out_dir = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir.strip()
        else (actual_root / conv_id / "scratch" / "retro-digest")
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    extra, ex_err = _parse_extra_ids(args.extra_ids, actual_root, brain_root)
    if ex_err is not None or extra is None:
        err = ex_err or {"error": "invalid --extra-ids", "fix": "Verify --extra-ids."}
        extra_err = {k: v for k, v in err.items() if k not in ("error", "fix")}
        return _fail(str(err["error"]), str(err["fix"]), **extra_err)

    main_digest, main_steps, main_children, main_upstreams = digest_transcript(main_path, conv_id, role="main")

    # Breadth-first lineage discovery: first trace upstream sessions via spec/checkpoint markers,
    # then traverse child sessions spawned by main, upstream, or --extra-ids.
    visited = {conv_id}
    upstream_pending = sorted(main_upstreams - visited)
    upstream_records: list[tuple[str, Path, str, int]] = []
    discovered_children: set[str] = set(main_children) | extra

    while upstream_pending:
        uid = upstream_pending.pop(0)
        if uid in visited:
            continue
        visited.add(uid)
        up = find_transcript(uid, actual_root) or (find_transcript(uid, None) if brain_root is None else None)
        if not up:
            continue
        udigest, usteps, uchildren, uupstreams = digest_transcript(up, uid, role="upstream")
        upstream_records.append((uid, up, udigest, usteps))
        discovered_children.update(uchildren)
        for earlier in sorted(uupstreams - visited):
            if earlier not in upstream_pending:
                upstream_pending.append(earlier)

    child_pending = sorted(discovered_children - visited)
    child_records: list[tuple[str, Path, str, int]] = []
    while child_pending:
        cid = child_pending.pop(0)
        if cid in visited:
            continue
        visited.add(cid)
        cp = find_transcript(cid, actual_root) or (find_transcript(cid, None) if brain_root is None else None)
        if not cp:
            continue
        cdigest, csteps, cchildren, _ = digest_transcript(cp, cid, role="child")
        child_records.append((cid, cp, cdigest, csteps))
        for grand in sorted(cchildren - visited):
            if grand not in child_pending:
                child_pending.append(grand)

    upstream_records.sort(key=lambda item: item[0])
    child_records.sort(key=lambda item: item[0])
    used_names: set[str] = set()
    files_meta: list[dict[str, object]] = []

    def _write_one(role: str, cid: str, src_path: Path, digest_text: str, steps: int) -> None:
        fname = _make_filename(role, cid, used_names)
        dest = out_dir / fname
        dest.write_text(digest_text, encoding="utf-8")
        files_meta.append({
            "role": role,
            "conv_id": cid,
            "steps": steps,
            "raw_bytes": src_path.stat().st_size,
            "digest_bytes": len(digest_text.encode("utf-8")),
            "path": str(dest),
        })

    _write_one("main", conv_id, main_path, main_digest, main_steps)
    for uid, up, udigest, usteps in upstream_records:
        _write_one("upstream", uid, up, udigest, usteps)
    for cid, cp, cdigest, csteps in child_records:
        _write_one("child", cid, cp, cdigest, csteps)

    out = {
        "conversation_id": conv_id,
        "brain_root": str(actual_root),
        "output_dir": str(out_dir),
        "upstream_ids": [item[0] for item in upstream_records],
        "child_ids": [item[0] for item in child_records],
        "total_raw_bytes": sum(int(item["raw_bytes"]) for item in files_meta),
        "total_digest_bytes": sum(int(item["digest_bytes"]) for item in files_meta),
        "files": files_meta,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
