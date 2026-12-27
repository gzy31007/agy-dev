#!/usr/bin/env python3
"""Resolve local AGY spec/checkpoint files from 8-char short codes, <short>/<slug>, UUIDs, or paths."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

BRAIN_SUBDIRS = ("antigravity", "antigravity-cli", "antigravity-ide")
EXACT_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
SHORT_PREFIX_RE = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f-]{0,27})?$", re.I)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SOURCE_SESSIONS_RE = re.compile(r"^\s*<!--\s*agy-source-sessions:\s*([0-9a-f,\s-]+?)\s*-->\s*$", re.I)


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


def extract_source_sessions(path: Path) -> list[str]:
    """Extract deduplicated, order-preserving UUIDs from the leading agy-source-sessions marker."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    except OSError:
        return []
    for line in lines:
        m = SOURCE_SESSIONS_RE.match(line)
        if not m:
            continue
        seen: set[str] = set()
        result: list[str] = []
        for token in m.group(1).split(","):
            cand = token.strip().lower()
            if EXACT_UUID_RE.match(cand) and cand not in seen:
                seen.add(cand)
                result.append(cand)
        return result
    return []


def _fail(error: str, fix: str, **extra: object) -> int:
    payload: dict[str, object] = {"error": error, "fix": fix, **extra}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def _looks_like_path(ref: str) -> bool:
    if ref.startswith(("/", "~", "./", "../")) or "\\" in ref:
        return True
    if len(ref) >= 3 and ref[1] == ":" and ref[2] in ("/", "\\"):
        return True
    if ref.lower().endswith(".md"):
        return True
    if ref.count("/") > 1:
        return True
    return False


def _infer_conv_id_from_path(path: Path) -> str:
    for parent in path.parents:
        if EXACT_UUID_RE.match(parent.name):
            return parent.name.lower()
    return ""


def _resolve_spec_in_conv_dir(conv_dir: Path, conv_id: str, slug: str | None) -> tuple[Path | None, list[dict[str, str]], str | None]:
    """Resolve target spec/checkpoint file inside one conversation directory."""
    if slug is not None:
        slug_spec = conv_dir / f"{slug}-spec.md"
        if slug_spec.is_file():
            return slug_spec, [], None
        if slug.lower() == "checkpoint":
            ckpt = conv_dir / "scratch" / "checkpoint.md"
            if ckpt.is_file():
                return ckpt, [], None
        available = _list_spec_candidates(conv_dir, conv_id)
        return None, available, f"spec for slug '{slug}' not found under session {conv_id}"

    default_spec = conv_dir / "spec.md"
    if default_spec.is_file():
        return default_spec, [], None

    slug_specs = sorted(p for p in conv_dir.glob("*-spec.md") if p.is_file())
    if len(slug_specs) == 1:
        return slug_specs[0], [], None
    if len(slug_specs) > 1:
        candidates = [
            {
                "ref": f"{conv_id[:8]}/{p.name[:-len('-spec.md')]}",
                "conversation_id": conv_id,
                "path": str(p.resolve()),
            }
            for p in slug_specs
        ]
        return None, candidates, f"multiple spec files found under session {conv_id}; specify <short>/<slug>"
    available = _list_spec_candidates(conv_dir, conv_id)
    return None, available, f"no spec.md or <slug>-spec.md found under session {conv_id}"


def _list_spec_candidates(conv_dir: Path, conv_id: str) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    default_spec = conv_dir / "spec.md"
    if default_spec.is_file():
        candidates.append({"ref": conv_id[:8], "conversation_id": conv_id, "path": str(default_spec.resolve())})
    for p in sorted(conv_dir.glob("*-spec.md")):
        if p.is_file():
            slug = p.name[: -len("-spec.md")]
            candidates.append({"ref": f"{conv_id[:8]}/{slug}", "conversation_id": conv_id, "path": str(p.resolve())})
    ckpt = conv_dir / "scratch" / "checkpoint.md"
    if ckpt.is_file():
        candidates.append({"ref": f"{conv_id[:8]}/checkpoint", "conversation_id": conv_id, "path": str(ckpt.resolve())})
    return candidates


def resolve_spec(ref: str, brain_root: Path | None = None, home: Path | None = None) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    """Resolve ref to (success_payload, error_payload)."""
    cleaned = re.sub(r"^Spec:\s*", "", ref.strip(), flags=re.I).strip()
    if not cleaned:
        return None, {
            "error": "missing --ref",
            "fix": "Pass --ref <8-char-code>, --ref <8-char-code>/<slug>, --ref <uuid>, or --ref <absolute-path>.",
            "candidates": [],
        }

    if _looks_like_path(cleaned):
        p = Path(cleaned).expanduser()
        if p.is_file():
            resolved = p.resolve()
            return {
                "path": str(resolved),
                "conversation_id": _infer_conv_id_from_path(resolved),
                "source_sessions": extract_source_sessions(resolved),
            }, None
        return None, {
            "error": f"spec file not found: {cleaned}",
            "fix": "Verify the file path or pass an 8-char session short code from /agy-dev:to-spec.",
            "candidates": [],
        }

    if "/" in cleaned:
        conv_ref, slug = cleaned.split("/", 1)
        conv_ref = conv_ref.strip().lower()
        slug = slug.strip()
        if not slug or not SLUG_RE.match(slug):
            return None, {
                "error": f"invalid spec slug: '{slug}'",
                "fix": "Use <8-char-code>/<slug> with alphanumeric, dot, underscore, or hyphen characters.",
                "candidates": [],
            }
    else:
        conv_ref = cleaned.lower()
        slug = None

    if not (EXACT_UUID_RE.match(conv_ref) or SHORT_PREFIX_RE.match(conv_ref)):
        return None, {
            "error": f"invalid spec reference: '{cleaned}'",
            "fix": "Pass at least an 8-char lowercase hex prefix, <prefix>/<slug>, full UUID, or an existing file path.",
            "candidates": [],
        }

    matches: dict[str, Path] = {}
    for root in _candidate_brain_dirs(brain_root, home=home):
        if not root.is_dir():
            continue
        if EXACT_UUID_RE.match(conv_ref):
            cand_dir = root / conv_ref
            if cand_dir.is_dir() and conv_ref not in matches:
                matches[conv_ref] = cand_dir
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            name_low = child.name.lower()
            if EXACT_UUID_RE.match(name_low) and name_low.startswith(conv_ref) and name_low not in matches:
                matches[name_low] = child

    if not matches:
        return None, {
            "error": f"no session matched reference '{conv_ref}'",
            "fix": "Check the 8-char short code or pass --brain-root <path-to-brain-dir>.",
            "candidates": [],
        }

    if len(matches) > 1:
        candidates = [{"conversation_id": cid, "dir": str(cdir.resolve())} for cid, cdir in sorted(matches.items())]
        return None, {
            "error": f"ambiguous short code '{conv_ref}' matched {len(matches)} sessions",
            "fix": "Pass a longer UUID prefix or full UUID from candidates to disambiguate.",
            "candidates": candidates,
        }

    conv_id, conv_dir = next(iter(matches.items()))
    target, spec_candidates, err_msg = _resolve_spec_in_conv_dir(conv_dir, conv_id, slug)
    if err_msg or target is None:
        fix_msg = (
            "Pass one of the candidate refs (e.g. --ref <short>/<slug>)."
            if spec_candidates
            else "Run /agy-dev:to-spec in the source session or verify the spec filename."
        )
        return None, {
            "error": err_msg or "spec file not found",
            "fix": fix_msg,
            "candidates": spec_candidates,
        }

    resolved = target.resolve()
    return {
        "path": str(resolved),
        "conversation_id": conv_id,
        "source_sessions": extract_source_sessions(resolved),
    }, None


def main() -> int:
    """CLI entrypoint for resolving local spec/checkpoint files."""
    ap = argparse.ArgumentParser(
        description="Resolve local AGY spec/checkpoint files by 8-char short code, <short>/<slug>, UUID, or path."
    )
    ap.add_argument("--ref", default="", help="8-char short code, <short>/<slug>, full UUID, or file path.")
    ap.add_argument("--brain-root", default="", help="Optional explicit AGY brain directory.")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    brain_root = Path(args.brain_root).expanduser() if args.brain_root.strip() else None
    result, err = resolve_spec(args.ref, brain_root=brain_root)
    if err is not None:
        return _fail(str(err["error"]), str(err["fix"]), candidates=err.get("candidates", []))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
