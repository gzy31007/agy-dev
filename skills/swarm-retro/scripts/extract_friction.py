#!/usr/bin/env python3
"""Read-only extractor for AGY main and child transcript friction signals."""
from __future__ import annotations

import argparse, json, os, re, sys
from pathlib import Path

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
SIGNAL_RE = re.compile(
    r"\b(P1(?:-\d+)?|FAIL|BLOCKED|REJECT|REWORK|TIMEOUT|TIMED OUT)\b"
    r"|打回|(?:已|触发|进入|发生)\s*熔断|命中阻断|阻断(?:项|问题)|(?:命令|执行|请求|等待)超时",
    re.I,
)
NEGATED_SIGNAL_RE = re.compile(
    r"(?:零|无|没有|未发现|0\s*条?)\s*(?:阻断(?:项|问题)?|P1(?:\s*阻断(?:项|问题)?)?|打回|返工|熔断)"
    r"|(?:###\s*)?阻断项(?:\s*[（(]P1[）)])?\*{0,2}\s*[:：\n]\s*无"
    r"|P1(?:-\d+)?(?:\s*[^\n：:]{0,12})?(?:已关闭|已修复|已解决|已落盘|均已)"
    r"|(?:针对)?全部\s*\d+\s*项\s*P1[^\n]{0,24}(?:完成修复|已修复|已关闭|已解决|均已准确落盘)"
    r"|返回最终\s*`?PASS`?\s*或\s*`?REJECT`?"
    r"|\"blockers\"\s*:\s*\[\s*\]",
    re.I,
)
AGENT_MESSAGE_RE = re.compile(r"\[Message\][^\n]*?\bcontent=(.*)", re.S)
REVIEW_PASS_RE = re.compile(r"审查结论\s*\n?\s*\*{0,2}\s*PASS\b", re.I)
HARD_REJECT_RE = re.compile(r"\bREJECT\b|打回|命中阻断|(?:已|触发|进入|发生)\s*熔断", re.I)
SEND_MSG_TOOLS = {"send_message", "post_message", "swarm_post"}
READ_FILE_RE = re.compile(r"(?:^|\n)(?:Showing lines \d+-\d+ of \d+|Partial read \(lines \d+-\d+ of \d+\))")
BATCH_SEARCH_RE = re.compile(r"(?:^|\n)## Query \d+ \[[^\]]+\]")
BATCH_PASS_RE = re.compile(r"(?:^|\n)Checks:\s*(\d+)/\1\s+passed\b(?!,\s*[1-9]\d*\s+failed)")
EDIT_SUCCESS_RE = re.compile(r"(?:^|\n)(?:Applied edits to \d+ file\(s\):|Made \d+ replacement(?:s)? in )")
VERIFY_FAIL_RE = re.compile(r"(?:^|\n)(?:Verify|Verification)\b.*(?:failed|exit(?:ed)?\s+(?:with\s+code\s+)?[1-9])", re.I)
BG_HANDOFF_RE = re.compile(r"Tool is running as a background task with task id:")
EXIT_RE = re.compile(r"Command exited with code (\d+)|\[FAIL \(exit (\d+)\)\]")
BATCH_FAIL_RE = re.compile(r"\bChecks:\s*\d+/\d+\s+passed,\s*[1-9]\d*\s+failed\b")
BRAIN_SUBDIRS = ("antigravity", "antigravity-cli", "antigravity-ide")
HARD_KINDS = {"tool_error", "nonzero_exit", "batch_check_failed"}


def _is_hard_event(ev: dict) -> bool:
    """Return True for hard error/failure signals that outrank soft keyword matches."""
    kind = str(ev.get("kind") or "")
    return kind in HARD_KINDS or kind.startswith("status_")


def _allocate_fair(buckets: list[list[dict]], budget: int) -> list[list[dict]]:
    """Allocate up to budget items across conversation buckets (index 0 is main)."""
    if budget <= 0:
        return [[] for _ in buckets]
    if sum(len(b) for b in buckets) <= budget:
        return [list(b) for b in buckets]

    quotas = [0] * len(buckets)
    remaining = budget
    if buckets and buckets[0]:
        main_cap = min(len(buckets[0]), max(1, (budget + 1) // 2))
        quotas[0] = main_cap
        remaining -= main_cap

    # Distribute remaining slots fairly across child sessions first; return any surplus to main.
    child_indices = list(range(1, len(buckets)))
    while remaining > 0 and child_indices:
        progressed = False
        for idx in child_indices:
            if remaining == 0:
                break
            if quotas[idx] < len(buckets[idx]):
                quotas[idx] += 1
                remaining -= 1
                progressed = True
        if not progressed:
            break

    if remaining > 0 and buckets:
        extra_main = min(len(buckets[0]) - quotas[0], remaining)
        quotas[0] += extra_main

    return [b[-q:] if q > 0 else [] for b, q in zip(buckets, quotas)]


def _select_events(per_conv: list[list[dict]], limit: int) -> list[dict]:
    """Select up to limit events: hard signals first, fair per-conversation quotas."""
    hard_buckets = [[e for e in evs if _is_hard_event(e)] for evs in per_conv]
    soft_buckets = [[e for e in evs if not _is_hard_event(e)] for evs in per_conv]
    picked_hard = _allocate_fair(hard_buckets, limit)
    used = sum(len(b) for b in picked_hard)
    picked_soft = _allocate_fair(soft_buckets, limit - used)

    selected: list[dict] = []
    for raw_evs, h_evs, s_evs in zip(per_conv, picked_hard, picked_soft):
        chosen_ids = {id(e) for e in h_evs} | {id(e) for e in s_evs}
        if chosen_ids:
            selected.extend(e for e in raw_evs if id(e) in chosen_ids)
    return selected


def _candidate_brain_dirs(brain_root: Path | None, home: Path | None = None) -> list[Path]:
    """Build ordered candidate brain roots across default and multi-profile AGY installs."""
    if brain_root:
        return [brain_root]
    candidates: list[Path] = []
    env_root = os.environ.get("ANTIGRAVITY_BRAIN_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root).expanduser())
    for parent in Path(__file__).resolve().parents:
        if parent.name == ".gemini":
            candidates.extend(parent / d / "brain" for d in BRAIN_SUBDIRS)
            break
    base_home = home or Path.home()
    candidates.extend(base_home / ".gemini" / d / "brain" for d in BRAIN_SUBDIRS)
    profiles_dir = base_home / ".agy-profiles"
    if profiles_dir.is_dir():
        for prof in sorted(profiles_dir.iterdir()):
            if prof.is_dir():
                candidates.extend(prof / ".gemini" / d / "brain" for d in BRAIN_SUBDIRS)
    seen: set[Path] = set()
    unique: list[Path] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def find_transcript(conv_id: str, brain_root: Path | None, home: Path | None = None) -> Path | None:
    """Locate transcript.jsonl for a conversation under brain_root or discovered profile dirs."""
    for root in _candidate_brain_dirs(brain_root, home=home):
        p = root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        if p.is_file():
            return p
    return None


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
                    return decoded
            except json.JSONDecodeError:
                pass
        return s[1:].replace("\\n", "\n").replace('\\"', '"')
    return val


def _extract_message_text(obj: dict) -> tuple[str, bool]:
    """Return (text_to_scan, is_agent_message) covering SYSTEM_MESSAGE and send_message tool_calls."""
    entry_type = obj.get("type")
    content = str(obj.get("content") or "")
    if entry_type == "SYSTEM_MESSAGE":
        m = AGENT_MESSAGE_RE.search(content)
        if m:
            body = m.group(1).replace("</SYSTEM_MESSAGE>", "").strip()
            return body, True
        return content, False
    if entry_type == "PLANNER_RESPONSE" and isinstance(obj.get("tool_calls"), list):
        parts = [content] if content.strip() else []
        found_send = False
        for tc in obj["tool_calls"]:
            if not isinstance(tc, dict) or tc.get("name") not in SEND_MSG_TOOLS:
                continue
            args = tc.get("args")
            if isinstance(args, dict):
                msg = _decode_tool_text(args.get("Message") or args.get("message") or "")
                if msg.strip():
                    parts.append(msg)
                    found_send = True
        if found_send:
            return "\n".join(parts), True
    return content, False


def scan_transcript(path: Path, conv_id: str, limit: int | None = None) -> tuple[list[dict], set[str]]:
    """Extract error, nonzero-exit, and review-signal entries plus referenced UUIDs."""
    events, refs = [], set()
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        refs.update(UUID_RE.findall(raw))
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        content = str(obj.get("content") or "")
        scan_text, is_agent_msg = _extract_message_text(obj)
        if "extract_friction.py" in content or '"child_ids":' in content or "extract_friction.py" in scan_text:
            continue
        entry_type = obj.get("type")
        head = content[:240]
        status = str(obj.get("status") or "").upper()
        is_bg_handoff = status == "RUNNING" and bool(BG_HANDOFF_RE.search(head))
        is_benign_edit = bool(EDIT_SUCCESS_RE.search(head)) and not VERIFY_FAIL_RE.search(content)
        is_benign_tool_output = (
            (entry_type == "GENERIC" and bool(READ_FILE_RE.search(head) or BATCH_SEARCH_RE.search(head) or BATCH_PASS_RE.search(head) or is_benign_edit))
            or is_bg_handoff
        )
        exit_code, error = obj.get("exit_code"), str(obj.get("error") or "").strip()
        if exit_code is None and not is_benign_tool_output and (m := EXIT_RE.search(content)):
            exit_code = int(m.group(1) or m.group(2))
        is_review_pass = bool(REVIEW_PASS_RE.search(scan_text)) and not HARD_REJECT_RE.search(scan_text)
        can_scan_review = (entry_type in ("GENERIC", "PLANNER_RESPONSE") or is_agent_msg) and not is_benign_tool_output and not is_review_pass
        cleaned = "" if not can_scan_review else NEGATED_SIGNAL_RE.sub("", scan_text)
        kind = (
            "tool_error" if error else
            "nonzero_exit" if isinstance(exit_code, int) and exit_code != 0 else
            "batch_check_failed" if (not is_benign_tool_output and BATCH_FAIL_RE.search(content)) else
            f"status_{status.lower()}" if status and status not in ("DONE", "OK", "RUNNING") else
            "review_or_rework_signal" if (can_scan_review and SIGNAL_RE.search(cleaned)) else
            None
        )
        if kind:
            snippet_src = scan_text if (is_agent_msg and scan_text.strip()) else content
            events.append({"conv_id": conv_id, "step": obj.get("step_index"), "kind": kind, "exit_code": exit_code, "error": error[:160], "snippet": " ".join(snippet_src.split())[:220]})
    return (_select_events([events], limit) if limit and limit > 0 else events), refs


def main() -> int:
    """CLI entrypoint for scanning main and referenced child transcripts."""
    ap = argparse.ArgumentParser(description="Extract friction signals from AGY transcripts.")
    ap.add_argument("--conversation-id", default=os.environ.get("ANTIGRAVITY_CONVERSATION_ID", ""))
    ap.add_argument("--brain-root", default="")
    ap.add_argument("--extra-ids", default="")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()
    if not args.conversation_id:
        print(json.dumps({"error": "missing --conversation-id or ANTIGRAVITY_CONVERSATION_ID"}, ensure_ascii=False))
        return 2
    brain_root = Path(args.brain_root).expanduser() if args.brain_root else None
    main_path = find_transcript(args.conversation_id, brain_root)
    if not main_path:
        print(json.dumps({"error": "transcript not found", "conversation_id": args.conversation_id}, ensure_ascii=False))
        return 1
    actual_root, limit = main_path.parents[3], max(1, args.limit)
    main_events, refs = scan_transcript(main_path, args.conversation_id)
    extra = {x.strip() for x in args.extra_ids.split(",") if x.strip()}
    children = []
    per_conv = [main_events]
    for cid in sorted((refs | extra) - {args.conversation_id}):
        cp = find_transcript(cid, actual_root)
        if cp:
            children.append(cid)
            per_conv.append(scan_transcript(cp, cid)[0])
    total_events = sum(len(evs) for evs in per_conv)
    selected = _select_events(per_conv, limit)
    out = {"conversation_id": args.conversation_id, "brain_root": str(actual_root), "child_ids": children, "event_count": total_events, "events": selected}
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
