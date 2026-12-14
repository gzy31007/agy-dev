#!/usr/bin/env python3
"""Read-only extractor for AGY main and child transcript friction signals."""
from __future__ import annotations

import argparse, json, os, re, sys
from pathlib import Path

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
SIGNAL_RE = re.compile(r"\b(P1|FAIL|BLOCKED|REJECT|REWORK|TIMEOUT|TIMED OUT)\b|打回|熔断|阻断|超时", re.I)
EXIT_RE = re.compile(r"Command exited with code (\d+)")
DEFAULT_BRAIN_DIRS = tuple(Path.home() / ".gemini" / d / "brain" for d in ("antigravity", "antigravity-cli", "antigravity-ide"))

def find_transcript(conv_id: str, brain_root: Path | None) -> Path | None:
    """Locate transcript.jsonl for a conversation under brain_root or defaults."""
    for root in ([brain_root] if brain_root else DEFAULT_BRAIN_DIRS):
        p = root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        if p.is_file():
            return p
    return None

def scan_transcript(path: Path, conv_id: str, limit: int) -> tuple[list[dict], set[str]]:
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
        if "extract_friction.py" in content or '"child_ids":' in content:
            continue
        exit_code, error = obj.get("exit_code"), str(obj.get("error") or "").strip()
        if exit_code is None and (m := EXIT_RE.search(content)):
            exit_code = int(m.group(1))
        status = str(obj.get("status") or "").upper()
        kind = ("tool_error" if error else
                "nonzero_exit" if isinstance(exit_code, int) and exit_code != 0 else
                f"status_{status.lower()}" if status and status not in ("DONE", "OK") else
                "review_or_rework_signal" if obj.get("type") in ("GENERIC", "PLANNER_RESPONSE") and SIGNAL_RE.search(content) else None)
        if kind:
            events.append({"conv_id": conv_id, "step": obj.get("step_index"), "kind": kind, "exit_code": exit_code, "error": error[:160], "snippet": " ".join(content.split())[:220]})
    return (events[-limit:] if limit > 0 else []), refs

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
    events, refs = scan_transcript(main_path, args.conversation_id, limit)
    extra = {x.strip() for x in args.extra_ids.split(",") if x.strip()}
    children = []
    for cid in sorted((refs | extra) - {args.conversation_id}):
        cp = find_transcript(cid, actual_root)
        if cp:
            children.append(cid)
            events.extend(scan_transcript(cp, cid, limit)[0])
    out = {"conversation_id": args.conversation_id, "brain_root": str(actual_root), "child_ids": children, "event_count": len(events), "events": events[-limit:]}
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
