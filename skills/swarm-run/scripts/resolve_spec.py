#!/usr/bin/env python3
"""Resolve and record local AGY Specs/details/checkpoints via centralized hub and multi-profile brain/."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SHARED_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SHARED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_SCRIPTS))

import spec_hub  # noqa: E402


def extract_source_sessions(path: Path) -> list[str]:
    """Extract deduplicated, order-preserving UUIDs from the leading agy-source-sessions marker."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    except OSError:
        return []
    return spec_hub.parse_source_sessions(lines)


def resolve_spec(
    ref: str,
    brain_root: Path | None = None,
    home: Path | None = None,
    spec_root: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    """Resolve ref to (success_payload, error_payload)."""
    return spec_hub.resolve_spec(
        ref,
        spec_root=spec_root,
        brain_root=brain_root,
        home=home,
        cwd=cwd,
        project=project,
    )


def _fail(payload: dict[str, object]) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def main() -> int:
    """CLI entrypoint for resolving or recording Dev Loop handoff entries on local Specs."""
    ap = argparse.ArgumentParser(
        description=(
            "Resolve local AGY Specs, details, and checkpoints by 8-char ID, slug, <id>/details/<topic>, "
            "UUID, or path; optionally append Dev Loop handoff records with --record."
        )
    )
    ap.add_argument("--ref", default="", help="8-char ID, slug, <id>/details/<topic>, <short>/<slug>, UUID, or path.")
    ap.add_argument("--spec-root", default="", help="Optional explicit centralized Spec root directory.")
    ap.add_argument("--brain-root", default="", help="Optional explicit AGY brain directory.")
    ap.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    ap.add_argument("--project", default="", help="Optional project name for slug disambiguation.")
    ap.add_argument("--record", action="store_true", help="Write a Dev Loop handoff record back to the resolved Spec.")
    ap.add_argument("--stage", choices=spec_hub.VALID_STAGES, default="run", help="Stage name when --record is set.")
    ap.add_argument("--branch", default="", help="Git branch name when --record is set.")
    ap.add_argument("--reviewed-sha", default="", help="Blind-reviewed commit SHA when --record is set.")
    ap.add_argument("--shipped", default="", help="Shipped SHA/tag/PR link when --record is set.")
    ap.add_argument("--note", default="", help="Concise one-line handoff summary when --record is set.")
    ap.add_argument("--deferred", default="", help="Optional deferred exemptions summary when --record is set.")
    ap.add_argument("--status", choices=spec_hub.VALID_STATUSES, default="", help="Optional explicit Spec status.")
    ap.add_argument("--session-id", default="", help="Override current conversation UUID.")
    ap.add_argument("--extra-sessions", default="", help="Comma-separated upstream UUIDs (e.g. from checkpoint).")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    spec_root = Path(args.spec_root).expanduser() if args.spec_root.strip() else None
    brain_root = Path(args.brain_root).expanduser() if args.brain_root.strip() else None
    cwd = Path(args.cwd)
    project = args.project.strip() or None

    if args.record:
        if not args.ref.strip():
            return _fail({
                "error": "missing --ref for --record",
                "fix": "Pass --ref <spec-id-or-path> alongside --record.",
            })
        extra = [
            tok.strip().lower()
            for tok in args.extra_sessions.split(",")
            if spec_hub.EXACT_UUID_RE.match(tok.strip())
        ]
        result, err = spec_hub.record_entry(
            ref=args.ref,
            stage=args.stage,
            branch=args.branch,
            reviewed_sha=args.reviewed_sha,
            shipped=args.shipped,
            note=args.note,
            deferred=args.deferred,
            status=args.status.strip() or None,
            session_id=args.session_id.strip() or None,
            extra_sessions=extra,
            spec_root=spec_root,
            brain_root=brain_root,
            cwd=cwd,
            project=project,
        )
        if err is not None:
            return _fail(err)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    result, err = resolve_spec(
        args.ref,
        brain_root=brain_root,
        spec_root=spec_root,
        cwd=cwd,
        project=project,
    )
    if err is not None:
        return _fail({
            "error": str(err["error"]),
            "fix": str(err["fix"]),
            "candidates": err.get("candidates", []),
        })
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
