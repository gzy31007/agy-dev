#!/usr/bin/env python3
"""Zero-dependency persistent Spec hub and Dev Loop handoff manager (stdlib only)."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

try:
    import pwd
except ImportError:  # Windows fallback
    pwd = None  # type: ignore[assignment]

BRAIN_SUBDIRS = ("antigravity", "antigravity-cli", "antigravity-ide")
EXACT_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
SHORT_PREFIX_RE = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f-]{0,27})?$", re.I)
HEX8_RE = re.compile(r"^[0-9a-f]{8}$", re.I)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+)$")
DETAIL_REF_RE = re.compile(r"^([^/\\]+)/details/([^/\\]+)$")

SOURCE_SESSIONS_RE = re.compile(r"^\ufeff?\s*<!--\s*agy-source-sessions:\s*([0-9a-f,\s-]*?)\s*-->\s*$", re.I)
DATE_STR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SPEC_META_RE = re.compile(r"^\s*<!--\s*agy-spec-meta:\s*(.+?)\s*-->\s*$", re.I)
DETAIL_META_RE = re.compile(r"^\s*<!--\s*agy-detail-meta:\s*(.+?)\s*-->\s*$", re.I)
TOP_STATUS_RE = re.compile(r"^> \[!(?:TODO|WIP|DONE|SUCCESS)\]")
QUESTION_CALLOUT_RE = re.compile(r"^\s*>\s*\[!QUESTION\](?:\s|$)")
TODO_ITEM_RE = re.compile(r"^\s*(?:[-*]|\d+\.)\s+TODO:")

_GRILL_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "skills" / "spec-grill" / "assets" / "spec-template.md"
_GRILL_TEMPLATE_FALLBACK_BODY = (
    "# <待命名> - 活 Spec\n"
    "> [!TODO] 起草中 | 填完下方想法后保存 (:w), 回左侧 CLI 推进; 任意处可用 `> [!QUESTION]` 留批注\n"
    "## 背景与痛点\n"
    "- (现状哪里不顺手, 为什么现在要改)\n"
    "## 期望行为与场景\n"
    "- (按 \"当 ... 时, 期望 ...; 如果 ... 出错, 则 ...\" 写清主路径与异常)\n"
    "## 约束与已知坑 (选填)\n"
    "- (技术限制, 须保留的旧行为或已知隐患)\n"
    "## 验收标准 (选填)\n"
    "- (做成什么样算满意, 可观测的结果是什么)\n"
    "## 明确不做 (选填)\n"
    "- (明确排除的范围或延后项)\n"
    "## 参考资料\n"
    "- (AI 自动填入开场附带的文件路径或链接; 没有可留空)\n"
)

HANDOFF_HEADING = "## Dev Loop 交接记录"
DETAILS_SUBHEADING = "### 细化附页"
LINKS_SUBHEADING = "### 关联 Spec"

VALID_STAGES = ("grill", "detail-grill", "rework", "run", "fix", "ship", "retro")
VALID_STATUSES = ("draft", "ready", "reviewed", "shipped")
VALID_RELS = ("bugfix", "feature", "extends", "ref")

ENTRY_LINE_RE = re.compile(r"^- \[([^\]]+)\]\s+\[([a-z-]+)\]\s*(.*)$")
DETAIL_LINE_RE = re.compile(r"^- \[([^\]]+)\]\(([^)]+)\)\s*\|\s*status:(\S+)\s*$")
LINK_LINE_RE = re.compile(r"^- \[(->|<-)\s+([a-z-]+)\]\s+([0-9a-f]{8})\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*$", re.I)

CURRENT_SPEC_SCHEMA = "2"
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
FULLWIDTH_PUNCT_RE = re.compile(r"[，。：；（）？！、「」“”‘’【】…—]")
SOURCE_PATH_LEAK_RE = re.compile(
    r"(?:^|[\s(`\"'])(?:src|lib|app|pkg|cmd|internal|scripts|tests|skills|agents|components|server|client)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+"
)
TEMPLATE_PLACEHOLDER_PATTERNS = (
    "<待命名>",
    "<必填>",
    "(待补充)",
    "(现状哪里不顺手",
    "(按 \"当 ... 时",
    "(技术限制, 须保留的旧行为",
    "(做成什么样算满意",
    "(明确排除的范围",
    "(AI 自动填入开场附带",
    "(本专项的边界约束",
)
REPO_RULE_DOC_CANDIDATES = (
    "AGENTS.md",
    "CODING_STANDARDS.md",
    "CONTRIBUTING.md",
    "VERIFICATION.md",
    "CLAUDE.md",
)
BANNED_PHRASES_FALLBACK = ("不是", "不能", "不把", "不等于", "不能看作")
STYLE_BANNED_FALLBACK = ("不再", "原先", "旧版", "已废弃", "实测", "已经", "口径", "红线", "踩坑")
INLINE_CODE_RE = re.compile(r"`[^`]+`")
IGNORED_SCAN_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", "target"})


def resolve_real_home(home: Path | None = None) -> Path:
    """Normalize multi-profile AGY HOME (<real>/.agy-profiles/<name>) back to the real user home."""
    candidate: Path | None = None
    if home is not None:
        candidate = home.expanduser()
    else:
        env_home = os.environ.get("HOME", "").strip()
        if env_home:
            candidate = Path(env_home).expanduser()
        else:
            if pwd is not None:
                try:
                    candidate = Path(pwd.getpwuid(os.getuid()).pw_dir)
                except KeyError:
                    candidate = None
            if candidate is None:
                candidate = Path.home()

    if candidate.parent.name == ".agy-profiles" and candidate.name:
        return candidate.parent.parent
    return candidate


def resolve_spec_root(spec_root: Path | None = None, home: Path | None = None) -> Path:
    """Resolve centralized Spec root: explicit arg > AGY_SPEC_ROOT > <real_home>/.agy-specs."""
    if spec_root is not None:
        return spec_root.expanduser()
    env_root = os.environ.get("AGY_SPEC_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser()
    return resolve_real_home(home) / ".agy-specs"


def candidate_brain_dirs(brain_root: Path | None = None, home: Path | None = None) -> list[Path]:
    """Build ordered candidate brain roots across default home and all .agy-profiles/* accounts."""
    if brain_root is not None:
        return [brain_root.expanduser()]
    candidates: list[Path] = []
    env_root = os.environ.get("ANTIGRAVITY_BRAIN_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root).expanduser())
    if home is None:
        for parent in Path(__file__).resolve().parents:
            if parent.name == ".gemini":
                candidates.extend(parent / d / "brain" for d in BRAIN_SUBDIRS)
                break
    raw_home = (home or Path.home()).expanduser()
    real_home = resolve_real_home(home)
    for base in (raw_home, real_home):
        candidates.extend(base / ".gemini" / d / "brain" for d in BRAIN_SUBDIRS)
    profiles_dir = real_home / ".agy-profiles"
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


def slugify(text: str) -> str:
    """Convert arbitrary text into a lowercase ASCII kebab-case slug."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.strip().lower())
    return cleaned.strip("-")


def detect_git_root(cwd: Path | None = None) -> Path | None:
    """Return resolved Git top-level directory for cwd, or None if not in a Git repo."""
    target = (cwd or Path.cwd()).expanduser().resolve()
    probe = target
    while not probe.is_dir():
        if probe.parent == probe:
            return None
        probe = probe.parent
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(probe),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return Path(proc.stdout.strip()).resolve()


def detect_project_name(cwd: Path | None = None, explicit_project: str | None = None) -> str:
    """Derive slugified project directory name from explicit arg, Git root, or cwd."""
    if explicit_project and explicit_project.strip():
        return slugify(explicit_project) or "project"
    git_root = detect_git_root(cwd)
    base = git_root if git_root is not None else (cwd or Path.cwd()).expanduser().resolve()
    return slugify(base.name) or "project"


def check_main_session_guard(env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    """Block subagent/worker Spec writes when CONVERSATION_ID != ROOT_CONVERSATION_ID."""
    source = env if env is not None else os.environ
    conv_id = str(source.get("ANTIGRAVITY_CONVERSATION_ID", "") or "").strip()
    root_id = str(source.get("ANTIGRAVITY_ROOT_CONVERSATION_ID", "") or "").strip()
    if conv_id and root_id and conv_id.lower() != root_id.lower():
        return {
            "error": (
                f"subagent_write_forbidden: Spec writes are restricted to the main session "
                f"(current={conv_id[:8]}, root={root_id[:8]})."
            ),
            "code": "SUBAGENT_WRITE_FORBIDDEN",
            "fix": (
                "Return your findings to the main session. Only the main conversation "
                "(ANTIGRAVITY_CONVERSATION_ID == ANTIGRAVITY_ROOT_CONVERSATION_ID) may write or update Specs."
            ),
        }
    return None


def resolve_session_id(
    explicit: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """Resolve and validate optional session UUID from explicit arg or ANTIGRAVITY_CONVERSATION_ID."""
    source = env if env is not None else os.environ
    if explicit is not None and explicit.strip():
        cand = explicit.strip().lower()
        if not EXACT_UUID_RE.match(cand):
            return "", {
                "error": f"invalid --session-id: '{explicit}'",
                "code": "INVALID_SESSION_ID",
                "fix": "Pass a valid 36-char lowercase UUID for --session-id or omit it to use ANTIGRAVITY_CONVERSATION_ID.",
            }
        return cand, None
    env_id = str(source.get("ANTIGRAVITY_CONVERSATION_ID", "") or "").strip().lower()
    if env_id and EXACT_UUID_RE.match(env_id):
        return env_id, None
    return "", None


def atomic_write_text(path: Path, text: str) -> None:
    """Atomically write UTF-8 text via sibling temporary file + os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(str(tmp_path), str(path))
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _parse_kv_comment(payload: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in payload.split(";"):
        chunk = part.strip()
        if not chunk or "=" not in chunk:
            continue
        k, v = chunk.split("=", 1)
        out[k.strip().lower()] = v.strip()
    return out


def parse_source_sessions(lines: list[str]) -> list[str]:
    """Extract deduplicated, order-preserving UUIDs from leading agy-source-sessions comment."""
    for line in lines[:3]:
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


def parse_spec_meta(lines: list[str]) -> dict[str, Any] | None:
    """Parse leading agy-spec-meta comment if present in the first 4 lines."""
    for line in lines[:4]:
        m = SPEC_META_RE.match(line)
        if not m:
            continue
        kv = _parse_kv_comment(m.group(1))
        raw_links = kv.get("links", "")
        links = [tok.strip().lower() for tok in raw_links.split(",") if HEX8_RE.match(tok.strip())]
        return {
            "id": kv.get("id", "").lower(),
            "project": kv.get("project", ""),
            "links": list(dict.fromkeys(links)),
            "status": kv.get("status", ""),
            "fp": kv.get("fp", "").lower(),
            "schema": kv.get("schema", ""),
        }
    return None


def parse_detail_meta(lines: list[str]) -> dict[str, str] | None:
    """Parse leading agy-detail-meta comment if present in the first 4 lines."""
    for line in lines[:4]:
        m = DETAIL_META_RE.match(line)
        if not m:
            continue
        kv = _parse_kv_comment(m.group(1))
        return {
            "main": kv.get("main", "").lower(),
            "topic": kv.get("topic", ""),
            "status": kv.get("status", "draft"),
            "fp": kv.get("fp", "").lower(),
        }
    return None


def _format_source_sessions_line(sessions: list[str]) -> str:
    dedup = list(dict.fromkeys(s.strip().lower() for s in sessions if EXACT_UUID_RE.match(s.strip())))
    if dedup:
        return f"<!-- agy-source-sessions: {','.join(dedup)} -->"
    return "<!-- agy-source-sessions: -->"


def _format_spec_meta_line(
    spec_id: str,
    project: str,
    links: list[str],
    status: str,
    *,
    fp: str = "",
    schema: str = "",
) -> str:
    dedup_links = list(dict.fromkeys(lk.strip().lower() for lk in links if HEX8_RE.match(lk.strip())))
    parts = [
        f"id={spec_id}",
        f"project={project}",
        f"links={','.join(dedup_links)}",
        f"status={status}",
    ]
    if fp:
        parts.append(f"fp={fp.lower()}")
    if schema:
        parts.append(f"schema={schema}")
    return f"<!-- agy-spec-meta: {'; '.join(parts)} -->"


def _format_detail_meta_line(main_id: str, topic: str, status: str, *, fp: str = "") -> str:
    parts = [f"main={main_id}", f"topic={topic}", f"status={status}"]
    if fp:
        parts.append(f"fp={fp.lower()}")
    return f"<!-- agy-detail-meta: {'; '.join(parts)} -->"


def _normalize_substantive_text(text: str) -> str:
    """Extract substantive content excluding header comments, top 1-line status callout, and handoff footer."""
    human_zone, _, _ = split_human_and_footer(text)
    lines = human_zone.splitlines()
    out: list[str] = []
    title_seen = False
    skip_next_status = False
    for idx, line in enumerate(lines):
        if idx < 4 and (
            SOURCE_SESSIONS_RE.match(line) or SPEC_META_RE.match(line) or DETAIL_META_RE.match(line)
        ):
            continue
        if skip_next_status:
            skip_next_status = False
            if TOP_STATUS_RE.match(line):
                continue
        if not title_seen and line.startswith("# "):
            title_seen = True
            skip_next_status = True
        out.append(line.rstrip())
    return "\n".join(out).strip()


def compute_detail_fingerprint(detail_path: Path) -> str:
    """Return 12-char SHA-256 fingerprint of a detail page's substantive body."""
    text = detail_path.read_text(encoding="utf-8", errors="replace")
    norm = _normalize_substantive_text(text)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def compute_spec_fingerprint(spec_path: Path) -> str:
    """Return 12-char SHA-256 fingerprint covering main human body + Agent contract + all detail pages.

    Excludes header metadata comments, top 1-line status callout, and bottom ## Dev Loop 交接记录,
    so status updates and handoff/retro log appends never invalidate reviews while edits to prose,
    execution contract, or detail pages deterministically change the fingerprint.
    """
    resolved = spec_path.resolve()
    h = hashlib.sha256()
    main_norm = _normalize_substantive_text(resolved.read_text(encoding="utf-8", errors="replace"))
    h.update(b"MAIN\n")
    h.update(main_norm.encode("utf-8"))
    if resolved.name == "spec.md":
        details_dir = resolved.parent / "details"
        if details_dir.is_dir():
            for p in sorted(details_dir.glob("*.md")):
                if p.is_file():
                    det_norm = _normalize_substantive_text(p.read_text(encoding="utf-8", errors="replace"))
                    h.update(f"\nDETAIL:{p.name}\n".encode("utf-8"))
                    h.update(det_norm.encode("utf-8"))
    return h.hexdigest()[:12]


def _iter_non_fenced_lines(path: Path) -> list[str]:
    """Read lines outside Markdown fenced code blocks (``` or ~~~)."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        stripped = line.lstrip()
        if not in_fence:
            if stripped.startswith(("```", "~~~")):
                ch = stripped[0]
                n = len(stripped) - len(stripped.lstrip(ch))
                if n >= 3:
                    in_fence = True
                    fence_char = ch
                    fence_len = n
                    continue
        else:
            if stripped.startswith(fence_char * fence_len) and stripped.lstrip(fence_char).strip() == "":
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue
        out.append(line)
    return out


def scan_unresolved_questions(path: Path) -> int:
    """Count > [!QUESTION] lines outside fenced code blocks."""
    return sum(1 for line in _iter_non_fenced_lines(path) if QUESTION_CALLOUT_RE.match(line))


def scan_unresolved_todos(path: Path) -> int:
    """Count list-item leading uppercase TODO: lines outside fenced code blocks."""
    return sum(1 for line in _iter_non_fenced_lines(path) if TODO_ITEM_RE.match(line))


def split_human_and_footer(text: str) -> tuple[str, str, bool]:
    """Split a spec document into (human_zone, footer_body, had_footer) preserving human bytes."""
    lines = text.splitlines(keepends=True)
    in_fence = False
    fence_char = ""
    fence_len = 0
    heading_idx: int | None = None

    for idx, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        stripped = line.lstrip()
        if not in_fence:
            if stripped.startswith(("```", "~~~")):
                ch = stripped[0]
                n = len(stripped) - len(stripped.lstrip(ch))
                if n >= 3:
                    in_fence = True
                    fence_char = ch
                    fence_len = n
                    continue
        else:
            if stripped.startswith(fence_char * fence_len) and stripped.lstrip(fence_char).strip() == "":
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue
        if line.strip() == HANDOFF_HEADING:
            heading_idx = idx
            break

    if heading_idx is None:
        return text, "", False

    cut_idx = heading_idx
    probe_idx = cut_idx - 1
    while probe_idx >= 0 and lines[probe_idx].strip() == "":
        probe_idx -= 1
    if probe_idx >= 0 and lines[probe_idx].strip() == "---":
        cut_idx = probe_idx
        if cut_idx > 0 and lines[cut_idx - 1].strip() == "":
            cut_idx -= 1

    human_zone = "".join(lines[:cut_idx])
    footer_body = "".join(lines[heading_idx + 1 :])
    return human_zone, footer_body, True


def parse_footer(footer_body: str) -> dict[str, Any]:
    """Parse structured entries, details, and links under ## Dev Loop 交接记录."""
    entries: list[dict[str, str]] = []
    details: list[dict[str, str]] = []
    links: list[dict[str, str]] = []
    extra_lines: list[str] = []

    section = "entries"
    for raw in footer_body.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s == DETAILS_SUBHEADING:
            section = "details"
            continue
        if s == LINKS_SUBHEADING:
            section = "links"
            continue

        if section == "entries":
            m = ENTRY_LINE_RE.match(s)
            if m:
                ts, stage, rest = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
                item: dict[str, str] = {
                    "raw": s,
                    "timestamp": ts,
                    "stage": stage,
                    "session": "",
                    "branch": "",
                    "reviewed": "",
                    "shipped": "",
                    "fp": "",
                    "deferred": "",
                    "note": "",
                }
                for chunk in rest.split(" | "):
                    part = chunk.strip()
                    if ":" not in part:
                        continue
                    k, v = part.split(":", 1)
                    key = k.strip().lower()
                    val = v.strip()
                    if key in ("session", "branch", "reviewed", "shipped", "fp", "deferred", "note"):
                        item[key] = val
                entries.append(item)
            else:
                extra_lines.append(s)
        elif section == "details":
            m = DETAIL_LINE_RE.match(s)
            if m:
                details.append({"topic": m.group(1).strip(), "rel_path": m.group(2).strip(), "status": m.group(3).strip()})
            else:
                extra_lines.append(s)
        elif section == "links":
            m = LINK_LINE_RE.match(s)
            if m:
                links.append({
                    "direction": m.group(1).strip(),
                    "rel": m.group(2).strip(),
                    "spec_id": m.group(3).strip().lower(),
                    "label": m.group(4).strip(),
                    "rel_path": m.group(5).strip(),
                })
            else:
                extra_lines.append(s)

    return {"entries": entries, "details": details, "links": links, "extra_lines": extra_lines}


def format_entry_line(
    *,
    stage: str,
    timestamp: str | None = None,
    session: str = "",
    branch: str = "",
    reviewed: str = "",
    shipped: str = "",
    fp: str = "",
    deferred: str = "",
    note: str = "",
) -> str:
    """Format one single-line Dev Loop handoff log entry."""
    ts = timestamp or dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    parts: list[str] = []
    if session:
        parts.append(f"session:{session}")
    if branch:
        parts.append(f"branch:{branch}")
    if reviewed:
        parts.append(f"reviewed:{reviewed}")
    if shipped:
        parts.append(f"shipped:{shipped}")
    if fp:
        parts.append(f"fp:{fp}")
    if deferred:
        clean_def = " ".join(deferred.replace("|", "/").split())
        parts.append(f"deferred:{clean_def}")
    if note:
        clean_note = " ".join(note.replace("|", "/").split())
        parts.append(f"note:{clean_note}")
    suffix = " | ".join(parts)
    return f"- [{ts}] [{stage}] {suffix}".rstrip()


def render_footer(parsed: dict[str, Any]) -> str:
    """Render deterministic ## Dev Loop 交接记录 footer content."""
    lines: list[str] = [HANDOFF_HEADING]
    for entry in parsed.get("entries", []):
        if entry.get("raw"):
            lines.append(entry["raw"])
        else:
            lines.append(
                format_entry_line(
                    stage=entry.get("stage", "run"),
                    timestamp=entry.get("timestamp") or None,
                    session=entry.get("session", ""),
                    branch=entry.get("branch", ""),
                    reviewed=entry.get("reviewed", ""),
                    shipped=entry.get("shipped", ""),
                    note=entry.get("note", ""),
                )
            )
    for extra in parsed.get("extra_lines", []):
        lines.append(extra)
    details = parsed.get("details", [])
    if details:
        lines.append(DETAILS_SUBHEADING)
        for item in details:
            lines.append(f"- [{item['topic']}]({item['rel_path']}) | status:{item['status']}")
    links = parsed.get("links", [])
    if links:
        lines.append(LINKS_SUBHEADING)
        for lk in links:
            lines.append(
                f"- [{lk['direction']} {lk['rel']}] {lk['spec_id']} | [{lk['label']}]({lk['rel_path']})"
            )
    return "\n".join(lines) + "\n"


def combine_human_and_footer(human_zone: str, footer_rendered: str) -> str:
    """Join untouched human zone and rendered footer with standard --- separator."""
    prefix = human_zone if human_zone.endswith(("\n", "\r\n")) else (human_zone + "\n")
    return f"{prefix}\n---\n{footer_rendered}"


def update_human_header_and_status(
    human_zone: str,
    *,
    add_sessions: list[str] | None = None,
    meta_updates: dict[str, Any] | None = None,
    detail_meta_updates: dict[str, str] | None = None,
    new_status_callout: str | None = None,
) -> str:
    """Update only header comments and optional 1-line status callout right below # Title."""
    lines = human_zone.splitlines(keepends=True)
    if not lines:
        return human_zone

    eol = "\r\n" if lines[0].endswith("\r\n") else "\n"

    # 1. Update line 1 agy-source-sessions if add_sessions provided
    if add_sessions:
        valid_adds = [s.strip().lower() for s in add_sessions if EXACT_UUID_RE.match(s.strip())]
        if valid_adds:
            found_idx = next((i for i in range(min(3, len(lines))) if SOURCE_SESSIONS_RE.match(lines[i])), None)
            if found_idx is not None:
                bom = "\ufeff" if lines[found_idx].startswith("\ufeff") else ""
                existing = parse_source_sessions([lines[found_idx]])
                merged = list(dict.fromkeys([*existing, *valid_adds]))
                if merged != existing:
                    lines[found_idx] = bom + _format_source_sessions_line(merged) + eol
            else:
                bom = "\ufeff" if lines[0].startswith("\ufeff") else ""
                if bom:
                    lines[0] = lines[0][1:]
                lines.insert(0, bom + _format_source_sessions_line(valid_adds) + eol)

    # 2. Update agy-spec-meta in place if present and meta_updates provided
    if meta_updates:
        meta_idx = next((i for i in range(min(4, len(lines))) if SPEC_META_RE.match(lines[i])), None)
        if meta_idx is not None:
            cur = parse_spec_meta([lines[meta_idx]]) or {}
            spec_id = str(meta_updates.get("id") or cur.get("id") or "")
            project = str(meta_updates.get("project") if "project" in meta_updates else cur.get("project", ""))
            links = list(meta_updates.get("links") if "links" in meta_updates else cur.get("links", []))
            status = str(meta_updates.get("status") if "status" in meta_updates else cur.get("status", ""))
            fp = str(meta_updates.get("fp") if "fp" in meta_updates else cur.get("fp", ""))
            schema = str(meta_updates.get("schema") if "schema" in meta_updates else cur.get("schema", ""))
            lines[meta_idx] = _format_spec_meta_line(spec_id, project, links, status, fp=fp, schema=schema) + eol

    # 3. Update agy-detail-meta in place if present and detail_meta_updates provided
    if detail_meta_updates:
        d_idx = next((i for i in range(min(4, len(lines))) if DETAIL_META_RE.match(lines[i])), None)
        if d_idx is not None:
            cur_d = parse_detail_meta([lines[d_idx]]) or {}
            main_id = str(detail_meta_updates.get("main") or cur_d.get("main") or "")
            topic = str(detail_meta_updates.get("topic") or cur_d.get("topic") or "")
            status = str(detail_meta_updates.get("status") or cur_d.get("status") or "draft")
            fp_d = str(detail_meta_updates.get("fp") if "fp" in detail_meta_updates else cur_d.get("fp", ""))
            lines[d_idx] = _format_detail_meta_line(main_id, topic, status, fp=fp_d) + eol

    # 4. Update single status callout immediately below first # Title (D10)
    if new_status_callout is not None:
        title_idx = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), None)
        if title_idx is not None and title_idx + 1 < len(lines):
            next_line = lines[title_idx + 1]
            if TOP_STATUS_RE.match(next_line):
                line_eol = "\r\n" if next_line.endswith("\r\n") else "\n"
                lines[title_idx + 1] = new_status_callout + line_eol

    return "".join(lines)


def _infer_conv_id_from_path(path: Path) -> str:
    for parent in path.parents:
        if EXACT_UUID_RE.match(parent.name):
            return parent.name.lower()
    return ""


def _dir_slug(dir_name: str) -> str:
    m = DATE_PREFIX_RE.match(dir_name)
    return m.group(1) if m else dir_name


def _scan_detail_files(main_spec_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    details_dir = main_spec_path.parent / "details"
    details: list[dict[str, Any]] = []
    if details_dir.is_dir():
        for p in sorted(details_dir.glob("*.md")):
            if not p.is_file():
                continue
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            dmeta = parse_detail_meta(lines) or {}
            topic = dmeta.get("topic") or p.stem
            status = dmeta.get("status") or "draft"
            sessions = parse_source_sessions(lines)
            q_count = scan_unresolved_questions(p)
            t_count = scan_unresolved_todos(p)
            details.append({
                "topic": topic,
                "path": str(p.resolve()),
                "rel_path": f"details/{p.name}",
                "status": status,
                "unresolved_questions": q_count,
                "unresolved_todos": t_count,
                "source_sessions": sessions,
            })
    draft_details = [d for d in details if d["status"] != "done"]
    return details, draft_details


def inspect_spec_file(path: Path, source: str = "hub") -> dict[str, Any]:
    """Read and parse all metadata, details, links, reviewed_sha, and warnings for a spec or detail file."""
    resolved = path.resolve()
    text = resolved.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    sessions = parse_source_sessions(lines)
    dmeta = parse_detail_meta(lines)
    if dmeta is not None:
        q_count = scan_unresolved_questions(resolved)
        t_count = scan_unresolved_todos(resolved)
        main_path = (resolved.parent.parent / "spec.md").resolve()
        warnings: list[str] = []
        if q_count > 0:
            warnings.append(f"Found {q_count} unresolved > [!QUESTION] annotation(s) in detail '{dmeta.get('topic') or resolved.stem}'.")
        if t_count > 0:
            warnings.append(f"Found {t_count} unresolved TODO: item(s) in detail '{dmeta.get('topic') or resolved.stem}'.")
        return {
            "kind": "detail",
            "source": source,
            "spec_id": dmeta.get("main", ""),
            "main_spec_id": dmeta.get("main", ""),
            "main_spec_path": str(main_path) if main_path.is_file() else "",
            "topic": dmeta.get("topic") or resolved.stem,
            "status": dmeta.get("status") or "draft",
            "path": str(resolved),
            "conversation_id": sessions[0] if sessions else _infer_conv_id_from_path(resolved),
            "source_sessions": sessions,
            "unresolved_questions": q_count,
            "unresolved_todos": t_count,
            "warnings": warnings,
        }

    meta = parse_spec_meta(lines) or {}
    _, footer_body, _ = split_human_and_footer(text)
    parsed_footer = parse_footer(footer_body)
    entries = parsed_footer["entries"]

    latest_reviewed_sha = ""
    latest_reviewed_fp = ""
    latest_shipped_ref = ""
    deferred_notes: list[str] = []
    for entry in reversed(entries):
        if not latest_reviewed_sha and entry.get("reviewed"):
            latest_reviewed_sha = entry["reviewed"]
            latest_reviewed_fp = entry.get("fp", "")
        if not latest_shipped_ref and entry.get("shipped"):
            latest_shipped_ref = entry["shipped"]
        if entry.get("deferred"):
            deferred_notes.append(entry["deferred"])
    deferred_notes.reverse()

    conv_id = _infer_conv_id_from_path(resolved) or (sessions[0] if sessions else "")
    spec_id = str(meta.get("id") or (conv_id[:8] if conv_id else ""))
    project = str(meta.get("project") or (resolved.parent.parent.name if source == "hub" else ""))
    slug = _dir_slug(resolved.parent.name) if source == "hub" else resolved.stem
    status = str(meta.get("status") or "")
    schema = str(meta.get("schema") or "")
    locked_fp = str(meta.get("fp") or "")
    current_fp = compute_spec_fingerprint(resolved)

    review_stale = False
    stale_reviewed_sha = ""
    effective_reviewed_sha = latest_reviewed_sha
    if latest_reviewed_sha and latest_reviewed_fp and current_fp != latest_reviewed_fp:
        review_stale = True
        stale_reviewed_sha = latest_reviewed_sha
        effective_reviewed_sha = ""

    spec_modified_since_ready = bool(locked_fp and current_fp != locked_fp)

    details, draft_details = _scan_detail_files(resolved) if resolved.name == "spec.md" else ([], [])
    main_q = scan_unresolved_questions(resolved)
    total_q = main_q + sum(int(d["unresolved_questions"]) for d in details)
    main_t = scan_unresolved_todos(resolved)
    total_t = main_t + sum(int(d["unresolved_todos"]) for d in details)

    warnings = []
    if total_q > 0:
        warnings.append(
            f"Found {total_q} unresolved > [!QUESTION] annotation(s) in Spec/details; resolve or confirm before proceeding."
        )
    if total_t > 0:
        warnings.append(
            f"Found {total_t} unresolved TODO: item(s) in Spec/details; fill or confirm before proceeding."
        )
    if draft_details:
        topics = ", ".join(str(d["topic"]) for d in draft_details)
        warnings.append(
            f"Found {len(draft_details)} draft detail page(s) not yet finalized: {topics}; "
            f"finalize via /agy-dev:spec-grill Spec: {spec_id}/details/<topic> or confirm before proceeding."
        )
    if review_stale:
        warnings.append(
            f"Spec body, execution contract, or detail page changed after review '{stale_reviewed_sha}'; "
            "previous review is now historical and must be re-verified."
        )
    elif spec_modified_since_ready and status in ("ready", "reviewed"):
        warnings.append(
            "Spec content or detail page changed after finalization; re-run preflight and re-finalize before handoff."
        )

    return {
        "kind": "spec",
        "source": source,
        "spec_id": spec_id,
        "project": project,
        "slug": slug,
        "dir_name": resolved.parent.name,
        "status": status,
        "schema": schema,
        "fingerprint": current_fp,
        "locked_fp": locked_fp,
        "spec_modified_since_ready": spec_modified_since_ready,
        "path": str(resolved),
        "conversation_id": conv_id,
        "source_sessions": sessions,
        "meta_links": list(meta.get("links", [])),
        "details": details,
        "draft_details": draft_details,
        "links": parsed_footer["links"],
        "entries": entries,
        "reviewed_sha": effective_reviewed_sha,
        "stale_reviewed_sha": stale_reviewed_sha,
        "review_stale": review_stale,
        "deferred_notes": deferred_notes,
        "shipped_ref": latest_shipped_ref,
        "unresolved_questions": total_q,
        "unresolved_todos": total_t,
        "warnings": warnings,
    }


def _scan_hub_specs(spec_root: Path) -> list[dict[str, Any]]:
    """Scan centralized <spec_root>/<project>/<spec-dir>/spec.md files."""
    if not spec_root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for proj_dir in sorted(spec_root.iterdir()):
        if not proj_dir.is_dir() or proj_dir.name.startswith("."):
            continue
        for spec_dir in sorted(proj_dir.iterdir()):
            if not spec_dir.is_dir() or spec_dir.name.startswith("."):
                continue
            spec_file = spec_dir / "spec.md"
            if not spec_file.is_file():
                continue
            info = inspect_spec_file(spec_file, source="hub")
            if not info["project"]:
                info["project"] = proj_dir.name
            found.append(info)
    return found


def _looks_like_path(ref: str) -> bool:
    if DETAIL_REF_RE.match(ref):
        return False
    if ref.startswith(("/", "~", "./", "../")) or "\\" in ref:
        return True
    if len(ref) >= 3 and ref[1] == ":" and ref[2] in ("/", "\\"):
        return True
    if ref.lower().endswith(".md"):
        return True
    if ref.count("/") > 1:
        return True
    return False


def _list_brain_spec_candidates(conv_dir: Path, conv_id: str) -> list[dict[str, str]]:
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


def _resolve_spec_in_brain_dir(
    conv_dir: Path,
    conv_id: str,
    slug: str | None,
) -> tuple[Path | None, list[dict[str, str]], str | None]:
    if slug is not None:
        slug_spec = conv_dir / f"{slug}-spec.md"
        if slug_spec.is_file():
            return slug_spec, [], None
        if slug.lower() == "checkpoint":
            ckpt = conv_dir / "scratch" / "checkpoint.md"
            if ckpt.is_file():
                return ckpt, [], None
        available = _list_brain_spec_candidates(conv_dir, conv_id)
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
    available = _list_brain_spec_candidates(conv_dir, conv_id)
    return None, available, f"no spec.md or <slug>-spec.md found under session {conv_id}"


def _resolve_in_brain(
    cleaned: str,
    brain_root: Path | None,
    home: Path | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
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
            "error": f"spec reference not found: '{cleaned}'",
            "fix": "Pass an 8-char spec ID, <slug>, <id>/details/<topic>, full UUID, or an existing file path.",
            "candidates": [],
        }

    matches: dict[str, Path] = {}
    for root in candidate_brain_dirs(brain_root, home=home):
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
            "error": f"no spec or session matched reference '{conv_ref}'",
            "fix": "Check the 8-char spec ID/slug, AGY_SPEC_ROOT, or pass --brain-root <path-to-brain-dir>.",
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
    target, spec_candidates, err_msg = _resolve_spec_in_brain_dir(conv_dir, conv_id, slug)
    if err_msg or target is None:
        fix_msg = (
            "Pass one of the candidate refs (e.g. --ref <short>/<slug>)."
            if spec_candidates
            else "Run /agy-dev:to-spec or /agy-dev:spec-grill in the source session or verify the spec filename."
        )
        return None, {
            "error": err_msg or "spec file not found",
            "fix": fix_msg,
            "candidates": spec_candidates,
        }

    info = inspect_spec_file(target, source="brain")
    info["conversation_id"] = conv_id
    return info, None


def resolve_spec(
    ref: str,
    *,
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve ref from centralized hub first, then fallback to multi-profile brain/."""
    cleaned = re.sub(r"^Spec:\s*", "", ref.strip(), flags=re.I).strip()
    if not cleaned:
        return None, {
            "error": "missing --ref",
            "fix": "Pass --ref <8-char-id>, --ref <slug>, --ref <id>/details/<topic>, --ref <uuid>, or --ref <path>.",
            "candidates": [],
        }

    # 1. Explicit detail reference: <main-ref>/details/<topic>
    m_detail = DETAIL_REF_RE.match(cleaned)
    if m_detail:
        main_ref = m_detail.group(1).strip()
        raw_topic = m_detail.group(2).strip()
        topic = raw_topic[:-3] if raw_topic.lower().endswith(".md") else raw_topic
        if not SLUG_RE.match(topic):
            return None, {
                "error": f"invalid detail topic: '{raw_topic}'",
                "fix": "Use alphanumeric, dot, underscore, or hyphen characters for detail topic.",
                "candidates": [],
            }
        main_info, main_err = resolve_spec(
            main_ref,
            spec_root=spec_root,
            brain_root=brain_root,
            home=home,
            cwd=cwd,
            project=project,
        )
        if main_err is not None or main_info is None:
            return None, main_err
        main_path = Path(str(main_info["path"]))
        detail_path = main_path.parent / "details" / f"{topic}.md"
        if detail_path.is_file():
            info = inspect_spec_file(detail_path, source=str(main_info.get("source") or "hub"))
            info["main_spec_id"] = str(main_info.get("spec_id") or info.get("main_spec_id") or "")
            info["spec_id"] = info["main_spec_id"]
            info["main_spec_path"] = str(main_path.resolve())
            return info, None
        candidates = [
            {
                "ref": f"{main_info['spec_id']}/details/{d['topic']}",
                "topic": d["topic"],
                "status": d["status"],
                "path": d["path"],
            }
            for d in main_info.get("details", [])
        ]
        return None, {
            "error": f"detail page '{topic}' not found under Spec '{main_info['spec_id']}'",
            "fix": (
                f"Create it with `spec_cli.py detail --main {main_info['spec_id']} --topic {topic}` "
                "or pick an existing detail from candidates."
            ),
            "candidates": candidates,
        }

    # 2. Direct filesystem path
    if _looks_like_path(cleaned):
        p = Path(cleaned).expanduser()
        if p.is_file():
            resolved = p.resolve()
            source = "brain" if _infer_conv_id_from_path(resolved) else "path"
            return inspect_spec_file(resolved, source=source), None
        return None, {
            "error": f"spec file not found: {cleaned}",
            "fix": "Verify the file path or pass an 8-char spec ID or slug.",
            "candidates": [],
        }

    # 3. Centralized Spec hub search (skip default ~/.agy-specs when explicit --brain-root only in isolated tests)
    should_scan_hub = (
        spec_root is not None
        or bool(os.environ.get("AGY_SPEC_ROOT", "").strip())
        or brain_root is None
    )
    if should_scan_hub and "/" not in cleaned:
        eff_spec_root = resolve_spec_root(spec_root=spec_root, home=home)
        hub_specs = _scan_hub_specs(eff_spec_root)
        low = cleaned.lower()
        cur_proj = detect_project_name(cwd=cwd, explicit_project=project) if (cwd is not None or project) else detect_project_name()

        id_matches: list[dict[str, Any]] = []
        if HEX8_RE.match(low):
            id_matches = [s for s in hub_specs if str(s.get("spec_id", "")).lower() == low]
        elif EXACT_UUID_RE.match(low):
            id_matches = [s for s in hub_specs if low in s.get("source_sessions", [])]
            if not id_matches:
                id_matches = [s for s in hub_specs if str(s.get("spec_id", "")).lower() == low[:8]]

        if len(id_matches) == 1:
            return id_matches[0], None
        if len(id_matches) > 1:
            proj_filtered = [s for s in id_matches if s.get("project") == cur_proj]
            if len(proj_filtered) == 1:
                return proj_filtered[0], None
            return None, {
                "error": f"ambiguous spec ID '{cleaned}' matched {len(id_matches)} specs",
                "fix": "Pass --project <project> or the explicit spec file path from candidates.",
                "candidates": [
                    {"spec_id": s["spec_id"], "project": s["project"], "slug": s["slug"], "path": s["path"]}
                    for s in id_matches
                ],
            }

        # Match by directory name or date-stripped slug
        if SLUG_RE.match(cleaned) and not EXACT_UUID_RE.match(low):
            slug_matches = [
                s
                for s in hub_specs
                if str(s.get("slug", "")).lower() == low or str(s.get("dir_name", "")).lower() == low
            ]
            if len(slug_matches) == 1:
                return slug_matches[0], None
            if len(slug_matches) > 1:
                proj_filtered = [s for s in slug_matches if s.get("project") == cur_proj]
                if len(proj_filtered) == 1:
                    return proj_filtered[0], None
                return None, {
                    "error": f"ambiguous spec slug '{cleaned}' matched {len(slug_matches)} specs across projects",
                    "fix": "Pass the 8-char spec ID or specify --project <project> from candidates.",
                    "candidates": [
                        {"spec_id": s["spec_id"], "project": s["project"], "slug": s["slug"], "path": s["path"]}
                        for s in slug_matches
                    ],
                }

    # 4. Fallback to legacy brain/ resolution
    return _resolve_in_brain(cleaned, brain_root=brain_root, home=home)


def _existing_spec_ids(
    spec_root: Path,
    brain_root: Path | None,
    home: Path | None,
    *,
    scan_brain: bool = True,
) -> set[str]:
    ids: set[str] = set()
    for item in _scan_hub_specs(spec_root):
        sid = str(item.get("spec_id") or "").lower()
        if sid:
            ids.add(sid)
    if scan_brain:
        for root in candidate_brain_dirs(brain_root, home=home):
            if not root.is_dir():
                continue
            for child in root.iterdir():
                if child.is_dir() and EXACT_UUID_RE.match(child.name):
                    ids.add(child.name[:8].lower())
    return ids


def _allocate_spec_id(
    session_id: str,
    spec_root: Path,
    brain_root: Path | None,
    home: Path | None,
    *,
    scan_brain: bool = True,
) -> str:
    used = _existing_spec_ids(spec_root, brain_root, home, scan_brain=scan_brain)
    if session_id and EXACT_UUID_RE.match(session_id):
        cand = session_id[:8].lower()
        if cand not in used:
            return cand
    for _ in range(100):
        cand = secrets.token_hex(4)
        if cand not in used:
            return cand
    return secrets.token_hex(4)


def _load_grill_template_body(template_path: Path | None = None) -> str:
    """Load grill Spec body from assets/spec-template.md (stripping metadata comments) with inline fallback."""
    target = template_path or _GRILL_TEMPLATE_PATH
    try:
        if target.is_file():
            raw_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
            start_idx = 0
            while start_idx < min(4, len(raw_lines)):
                ln = raw_lines[start_idx]
                if ln.lstrip("\ufeff").startswith("<!-- agy-source-sessions:") or ln.lstrip().startswith("<!-- agy-spec-meta:"):
                    start_idx += 1
                    continue
                break
            body = "\n".join(raw_lines[start_idx:]).rstrip("\r\n")
            if body:
                return body + "\n"
    except OSError:
        pass
    return _GRILL_TEMPLATE_FALLBACK_BODY


def _default_spec_body(title: str, template: str, status: str) -> str:
    if template == "to-spec":
        callout = "> [!DONE] 定稿封板 | 已固化开发执行契约, 可交由 /agy-dev:swarm-run 执行" if status == "ready" else "> [!TODO] 起草中 | 待补全契约正文"
        return (
            f"# {title}\n"
            f"{callout}\n"
            "## 1. 目标与范围\n"
            "- (待补充)\n"
            "## 2. 用户豁免项\n"
            "- (无)\n"
            "## 3. 已锁定约束与参考规范\n"
            "- (待补充)\n"
            "## 4. 输入资料与预期产出\n"
            "- (待补充)\n"
            "## 5. 验收与独立审校标准\n"
            "- (待补充)\n"
            "## 6. 待确认项与风险\n"
            "- (无)\n"
        )
    if template == "empty":
        callout = "> [!DONE] 定稿封板" if status == "ready" else "> [!TODO] 起草中"
        return f"# {title}\n{callout}\n"
    return _load_grill_template_body().replace("<待命名>", title, 1)


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def init_spec(
    *,
    cwd: Path | None = None,
    project: str | None = None,
    slug: str | None = None,
    title: str | None = None,
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    custom_path: Path | None = None,
    allow_in_repo: bool = False,
    session_id: str | None = None,
    extra_sessions: list[str] | None = None,
    status: str = "draft",
    template: str = "grill",
    link_to: str | None = None,
    rel: str = "extends",
    date_str: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Initialize a new Spec in centralized hub (or explicit custom path) with safety guards."""
    guard = check_main_session_guard(env)
    if guard is not None:
        return None, guard
    if status not in VALID_STATUSES:
        return None, {
            "error": f"invalid --status: '{status}'",
            "fix": f"Choose --status from: {', '.join(VALID_STATUSES)}.",
        }
    if status == "ready" and template in ("grill", "to-spec", "empty"):
        return None, {
            "error": (
                "ready_requires_preflight: engineering Specs must start in 'draft' status and pass "
                "finalization preflight after filling substantive content."
            ),
            "code": "READY_REQUIRES_PREFLIGHT",
            "fix": "Initialize with --status draft, fill the contract body, then finalize via 'preflight' and 'record --status ready'.",
        }
    if rel not in VALID_RELS:
        return None, {
            "error": f"invalid --rel: '{rel}'",
            "fix": f"Choose --rel from: {', '.join(VALID_RELS)}.",
        }

    sid, sid_err = resolve_session_id(session_id, env)
    if sid_err is not None:
        return None, sid_err

    eff_cwd = (cwd or Path.cwd()).expanduser().resolve()
    if not eff_cwd.is_dir():
        return None, {
            "error": f"invalid --cwd: directory does not exist: {eff_cwd}",
            "code": "INVALID_CWD",
            "fix": "Pass an existing workspace directory for --cwd.",
        }
    eff_root = resolve_spec_root(spec_root=spec_root, home=home)
    proj = detect_project_name(cwd=eff_cwd, explicit_project=project)
    scan_brain = spec_root is None or brain_root is not None
    spec_id = _allocate_spec_id(sid, eff_root, brain_root, home, scan_brain=scan_brain)

    warnings: list[str] = []
    git_root = detect_git_root(eff_cwd)

    if custom_path is not None:
        target_path = custom_path.expanduser().resolve()
        if target_path.exists():
            return None, {
                "error": f"target spec file already exists: {target_path}",
                "code": "SPEC_ALREADY_EXISTS",
                "fix": "Choose a new --path or resume the existing spec with /agy-dev:spec-grill Spec: <path>.",
            }
        if git_root is not None and _is_within(target_path, git_root):
            warnings.append(
                f"Custom spec path '{target_path}' is inside Git repository '{git_root}'; "
                "ensure private specs are not committed to a public repository."
            )
        final_slug = slugify(slug) if slug else target_path.stem
    else:
        if date_str:
            if not DATE_STR_RE.match(date_str):
                return None, {
                    "error": f"invalid --date: '{date_str}' (must match YYYY-MM-DD)",
                    "code": "INVALID_DATE",
                    "fix": "Pass a valid calendar date in YYYY-MM-DD format (for example --date 2026-12-29).",
                }
            try:
                dt.date.fromisoformat(date_str)
            except ValueError:
                return None, {
                    "error": f"invalid calendar --date: '{date_str}'",
                    "code": "INVALID_DATE",
                    "fix": "Pass a valid calendar date in YYYY-MM-DD format (for example --date 2026-12-29).",
                }
            today = date_str
        else:
            today = dt.datetime.now().strftime("%Y-%m-%d")
        if slug and slug.strip():
            clean_slug = slugify(slug)
            if not clean_slug:
                return None, {
                    "error": f"invalid --slug: '{slug}' produced an empty ASCII slug",
                    "fix": "Pass an ASCII kebab-case slug (for example --slug auth-cache) or omit --slug for draft-<id>.",
                }
        else:
            clean_slug = f"draft-{spec_id}"
        dir_name = f"{today}-{clean_slug}"
        target_dir = eff_root / proj / dir_name
        if target_dir.exists():
            dir_name = f"{today}-{clean_slug}-{spec_id}"
            target_dir = eff_root / proj / dir_name
        target_path = target_dir / "spec.md"
        if not _is_within(target_path, eff_root):
            return None, {
                "error": f"resolved spec path '{target_path}' escapes spec root '{eff_root}'",
                "code": "PATH_TRAVERSAL",
                "fix": "Use plain ASCII values for --project, --slug, and --date without path separators.",
            }
        if git_root is not None and not allow_in_repo and _is_within(target_path, git_root):
            return None, {
                "error": (
                    f"in_repo_spec_forbidden: default spec path '{target_path}' falls inside "
                    f"Git repository '{git_root}'."
                ),
                "code": "IN_REPO_FORBIDDEN",
                "fix": (
                    "Point AGY_SPEC_ROOT / --spec-root outside the business Git repository "
                    "(default ~/.agy-specs), or pass --allow-in-repo / explicit --path if intentional."
                ),
            }
        final_slug = clean_slug

    # Validate --link target BEFORE creating the new file so failures leave no orphan spec
    linked_target: dict[str, Any] | None = None
    if link_to and link_to.strip():
        linked_target, link_err = resolve_spec(
            link_to,
            spec_root=spec_root,
            brain_root=brain_root,
            home=home,
            cwd=eff_cwd,
            project=proj,
        )
        if link_err is not None or linked_target is None:
            return None, link_err
        if linked_target.get("kind") == "detail":
            return None, {
                "error": f"cannot link to detail page '{link_to}'",
                "fix": f"Link to the main Spec ID instead: --link {linked_target.get('main_spec_id')}",
            }
        if not HEX8_RE.match(str(linked_target.get("spec_id") or "")):
            return None, {
                "error": f"link target '{link_to}' does not have a valid 8-char hex Spec ID",
                "code": "INVALID_LINK_TARGET_ID",
                "fix": "Ensure the target Spec has a valid agy-spec-meta id or leading session UUID before linking.",
            }

    sessions = list(dict.fromkeys([*(extra_sessions or []), *([sid] if sid else [])]))
    heading_title = (title or "").strip() or (final_slug if final_slug and not final_slug.startswith("draft-") else "<待命名>")
    content = (
        _format_source_sessions_line(sessions)
        + "\n"
        + _format_spec_meta_line(spec_id, proj, [], status, schema=CURRENT_SPEC_SCHEMA)
        + "\n"
        + _default_spec_body(heading_title, template=template, status=status)
    )
    atomic_write_text(target_path, content)

    link_result: dict[str, Any] | None = None
    if linked_target is not None:
        link_result, lk_err = link_specs(
            from_ref=str(target_path),
            to_ref=str(linked_target["path"]),
            rel=rel,
            spec_root=spec_root,
            brain_root=brain_root,
            home=home,
            cwd=eff_cwd,
            env=env,
        )
        if lk_err is not None:
            return None, lk_err

    return {
        "status": "CREATED",
        "spec_id": spec_id,
        "ref": spec_id,
        "project": proj,
        "slug": final_slug,
        "path": str(target_path.resolve()),
        "dir": str(target_path.parent.resolve()),
        "spec_status": status,
        "source_sessions": sessions,
        "linked": link_result,
        "warnings": warnings,
    }, None


def create_or_resume_detail(
    *,
    main_ref: str,
    topic: str,
    title: str | None = None,
    summary: str | None = None,
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
    session_id: str | None = None,
    register_main: bool | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Create or resume details/<topic>.md under a main Spec without sidecar collisions (D15)."""
    guard = check_main_session_guard(env)
    if guard is not None:
        return None, guard

    sid, sid_err = resolve_session_id(session_id, env)
    if sid_err is not None:
        return None, sid_err

    raw_topic = topic.strip()
    if raw_topic.lower().endswith(".md"):
        raw_topic = raw_topic[:-3]
    clean_topic = slugify(raw_topic)
    if not clean_topic or "/" in topic or "\\" in topic or ".." in topic:
        return None, {
            "error": f"invalid detail --topic: '{topic}'",
            "fix": "Pass a simple kebab-case topic name without slashes (for example --topic auth-flow).",
        }

    main_info, main_err = resolve_spec(
        main_ref,
        spec_root=spec_root,
        brain_root=brain_root,
        home=home,
        cwd=cwd,
        project=project,
    )
    if main_err is not None or main_info is None:
        return None, main_err
    if main_info.get("kind") == "detail":
        return None, {
            "error": f"cannot nest detail page under another detail page '{main_ref}'",
            "fix": f"Pass the main Spec ID instead: --main {main_info.get('main_spec_id')}",
        }

    main_path = Path(str(main_info["path"])).resolve()
    main_id = str(main_info.get("spec_id") or "")
    detail_path = main_path.parent / "details" / f"{clean_topic}.md"
    ref_str = f"{main_id}/details/{clean_topic}" if main_id else str(detail_path)

    if detail_path.is_file():
        # Resume existing detail page: NEVER touch main spec.md (D15 sidecar anti-collision)
        if sid:
            cur_text = detail_path.read_text(encoding="utf-8", errors="replace")
            updated = update_human_header_and_status(cur_text, add_sessions=[sid])
            if updated != cur_text:
                atomic_write_text(detail_path, updated)
        info = inspect_spec_file(detail_path, source=str(main_info.get("source") or "hub"))
        return {
            "status": "RESUMED",
            "kind": "detail",
            "main_spec_id": main_id,
            "main_spec_path": str(main_path),
            "topic": clean_topic,
            "path": str(detail_path.resolve()),
            "ref": ref_str,
            "detail_status": info.get("status", "draft"),
            "main_touched": False,
            "source_sessions": info.get("source_sessions", []),
        }, None

    # Create new detail page
    detail_sessions = [sid] if sid else []
    heading = (title or "").strip() or clean_topic
    summary_lines = [f"- {ln.strip()}" for ln in (summary or "").splitlines() if ln.strip()]
    summary_block = ("\n".join(summary_lines) + "\n") if summary_lines else ""
    detail_content = (
        _format_source_sessions_line(detail_sessions)
        + "\n"
        + _format_detail_meta_line(main_id, clean_topic, "draft")
        + "\n"
        + f"# {heading} - 细化附页\n"
        + f"> [!TODO] 附页起草中 | 所属主 Spec: {main_id}; 追问期仅读写本附页, 定稿后原子回签主 Spec\n"
        + "## 承接主 Spec 边界\n"
        + f"- 主 Spec: {main_id} ([spec.md](../spec.md))\n"
        + summary_block
        + "## 细化场景与行为\n"
        + "- (按 \"当 ... 时, 期望 ...; 如果 ... 出错, 则 ...\" 写清本专项的主路径与异常)\n"
        + "## 约束与验收 (选填)\n"
        + "- (本专项的边界约束与可观测结果)\n"
    )
    atomic_write_text(detail_path, detail_content)

    # Decide whether to register draft status in main spec footer (D15):
    # - explicit register_main=True -> register
    # - explicit register_main=False -> sidecar mode, zero touch to main spec
    # - register_main is None -> register only if current session belongs to main spec (or no sessions recorded)
    main_sessions = list(main_info.get("source_sessions", []))
    should_register = (
        register_main
        if register_main is not None
        else (not sid or not main_sessions or sid in main_sessions)
    )
    if should_register:
        _upsert_main_detail_status(main_path, clean_topic, "draft")

    return {
        "status": "CREATED",
        "kind": "detail",
        "main_spec_id": main_id,
        "main_spec_path": str(main_path),
        "topic": clean_topic,
        "path": str(detail_path.resolve()),
        "ref": ref_str,
        "detail_status": "draft",
        "main_touched": bool(should_register),
        "source_sessions": detail_sessions,
    }, None


def _upsert_main_detail_status(
    main_path: Path,
    topic: str,
    status: str,
    *,
    add_sessions: list[str] | None = None,
    timeline_entry: dict[str, str] | None = None,
) -> None:
    """Re-read latest main spec.md and atomically update footer detail status + optional timeline/sessions."""
    text = main_path.read_text(encoding="utf-8", errors="replace")
    human_zone, footer_body, _ = split_human_and_footer(text)
    if add_sessions:
        human_zone = update_human_header_and_status(human_zone, add_sessions=add_sessions)
    parsed = parse_footer(footer_body)

    rel_path = f"details/{topic}.md"
    updated = False
    for item in parsed["details"]:
        if item["topic"] == topic or item["rel_path"] == rel_path:
            item["topic"] = topic
            item["rel_path"] = rel_path
            item["status"] = status
            updated = True
            break
    if not updated:
        parsed["details"].append({"topic": topic, "rel_path": rel_path, "status": status})

    if timeline_entry is not None:
        parsed["entries"].append(timeline_entry)

    final_text = combine_human_and_footer(human_zone, render_footer(parsed))
    atomic_write_text(main_path, final_text)


def finalize_detail(
    *,
    ref: str | None = None,
    main_ref: str | None = None,
    topic: str | None = None,
    note: str = "",
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
    session_id: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Finalize details/<topic>.md (draft -> done) and atomically sign back into main spec.md."""
    guard = check_main_session_guard(env)
    if guard is not None:
        return None, guard
    sid, sid_err = resolve_session_id(session_id, env)
    if sid_err is not None:
        return None, sid_err

    effective_ref = (ref or "").strip()
    if not effective_ref and main_ref and topic:
        raw_t = topic.strip()
        if raw_t.lower().endswith(".md"):
            raw_t = raw_t[:-3]
        effective_ref = f"{main_ref.strip()}/details/{slugify(raw_t)}"
    if not effective_ref:
        return None, {
            "error": "missing detail reference",
            "fix": "Pass --ref <main-id>/details/<topic> or both --main <main-id> and --topic <topic>.",
        }

    detail_info, err = resolve_spec(
        effective_ref,
        spec_root=spec_root,
        brain_root=brain_root,
        home=home,
        cwd=cwd,
        project=project,
    )
    if err is not None or detail_info is None:
        return None, err
    if detail_info.get("kind") != "detail":
        return None, {
            "error": f"reference '{effective_ref}' is not a detail page",
            "fix": "Pass --ref <main-id>/details/<topic> pointing to a detail file under details/.",
        }

    detail_path = Path(str(detail_info["path"])).resolve()
    main_path = Path(str(detail_info.get("main_spec_path") or (detail_path.parent.parent / "spec.md"))).resolve()
    if not main_path.is_file():
        return None, {
            "error": f"main spec not found for detail '{detail_path}': {main_path}",
            "fix": "Ensure the parent main spec.md exists alongside details/.",
        }

    main_info = inspect_spec_file(main_path, source=str(detail_info.get("source") or "hub"))
    main_id = str(main_info.get("spec_id") or detail_info.get("main_spec_id") or "")
    det_topic = str(detail_info.get("topic") or detail_path.stem)

    # Shared preflight check for this detail page only (preserves file on failure)
    pf_res, pf_err = preflight_spec(
        ref=str(detail_path),
        cwd=cwd,
        spec_root=spec_root,
        brain_root=brain_root,
        home=home,
        project=project,
    )
    if pf_err is not None:
        return None, pf_err
    if pf_res is not None and pf_res.get("status") != "PASS":
        return None, {
            "error": f"detail page '{det_topic}' failed finalization preflight",
            "code": "DETAIL_PREFLIGHT_FAILED",
            "blockers": pf_res.get("blockers", []),
            "fix": "Resolve all preflight blockers in this detail page and re-run detail-done.",
        }

    # 1. Update detail page itself
    det_fp = compute_detail_fingerprint(detail_path)
    d_text = detail_path.read_text(encoding="utf-8", errors="replace")
    d_updated = update_human_header_and_status(
        d_text,
        add_sessions=[sid] if sid else None,
        detail_meta_updates={"main": main_id, "topic": det_topic, "status": "done", "fp": det_fp},
        new_status_callout=f"> [!DONE] 附页定稿 | 已回签主 Spec {main_id}",
    )
    atomic_write_text(detail_path, d_updated)

    # 2. Atomically sign back into main spec.md (re-reading latest disk content)
    all_detail_sessions = list(dict.fromkeys([*detail_info.get("source_sessions", []), *([sid] if sid else [])]))
    clean_note = f"{det_topic}: {note.strip()}" if note.strip() else f"附页 {det_topic} 定稿回签"
    entry_line = format_entry_line(stage="detail-grill", session=sid, note=clean_note)
    _upsert_main_detail_status(
        main_path,
        det_topic,
        "done",
        add_sessions=all_detail_sessions,
        timeline_entry={"raw": entry_line},
    )

    return {
        "status": "DONE",
        "kind": "detail",
        "main_spec_id": main_id,
        "main_spec_path": str(main_path),
        "topic": det_topic,
        "path": str(detail_path),
        "detail_status": "done",
        "signed_sessions": all_detail_sessions,
    }, None


def _upsert_spec_link(
    spec_path: Path,
    *,
    direction: str,
    rel: str,
    other_id: str,
    other_label: str,
    other_path: Path,
) -> None:
    """Idempotently add/update a link entry in header meta and footer ### 关联 Spec without touching human body."""
    text = spec_path.read_text(encoding="utf-8", errors="replace")
    human_zone, footer_body, _ = split_human_and_footer(text)
    lines = human_zone.splitlines()
    meta = parse_spec_meta(lines)
    if meta is not None and HEX8_RE.match(other_id):
        new_links = list(dict.fromkeys([*meta.get("links", []), other_id.lower()]))
        human_zone = update_human_header_and_status(human_zone, meta_updates={"links": new_links})

    parsed = parse_footer(footer_body)
    try:
        rel_path = os.path.relpath(str(other_path.resolve()), start=str(spec_path.parent.resolve())).replace("\\", "/")
    except ValueError:
        rel_path = str(other_path.resolve()).replace("\\", "/")
    matched = False
    for lk in parsed["links"]:
        if lk["direction"] == direction and lk["spec_id"].lower() == other_id.lower():
            lk["rel"] = rel
            lk["label"] = other_label
            lk["rel_path"] = rel_path
            matched = True
            break
    if not matched:
        parsed["links"].append({
            "direction": direction,
            "rel": rel,
            "spec_id": other_id.lower(),
            "label": other_label,
            "rel_path": rel_path,
        })

    final_text = combine_human_and_footer(human_zone, render_footer(parsed))
    atomic_write_text(spec_path, final_text)


def link_specs(
    *,
    from_ref: str,
    to_ref: str,
    rel: str = "extends",
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Create idempotent bidirectional links (-> forward, <- backlink) between two peer Specs."""
    guard = check_main_session_guard(env)
    if guard is not None:
        return None, guard
    if rel not in VALID_RELS:
        return None, {
            "error": f"invalid --rel: '{rel}'",
            "fix": f"Choose --rel from: {', '.join(VALID_RELS)}.",
        }

    src_info, src_err = resolve_spec(
        from_ref, spec_root=spec_root, brain_root=brain_root, home=home, cwd=cwd, project=project
    )
    if src_err is not None or src_info is None:
        return None, src_err
    dst_info, dst_err = resolve_spec(
        to_ref, spec_root=spec_root, brain_root=brain_root, home=home, cwd=cwd, project=project
    )
    if dst_err is not None or dst_info is None:
        return None, dst_err

    if src_info.get("kind") == "detail" or dst_info.get("kind") == "detail":
        return None, {
            "error": "bidirectional links only apply to peer main Specs, not detail pages",
            "fix": "Pass main Spec IDs for both --from and --to.",
        }

    src_path = Path(str(src_info["path"])).resolve()
    dst_path = Path(str(dst_info["path"])).resolve()
    if src_path == dst_path:
        return None, {
            "error": "cannot link a Spec to itself",
            "fix": "Pass two distinct Spec references for --from and --to.",
        }

    src_id = str(src_info.get("spec_id") or "")
    dst_id = str(dst_info.get("spec_id") or "")
    if not HEX8_RE.match(src_id) or not HEX8_RE.match(dst_id):
        return None, {
            "error": f"both Specs must have valid 8-char hex IDs (from='{src_id}', to='{dst_id}')",
            "fix": "Ensure both Specs have a valid agy-spec-meta id or session UUID.",
        }

    src_label = str(src_info.get("dir_name") or src_info.get("slug") or src_id)
    dst_label = str(dst_info.get("dir_name") or dst_info.get("slug") or dst_id)

    _upsert_spec_link(src_path, direction="->", rel=rel, other_id=dst_id, other_label=dst_label, other_path=dst_path)
    _upsert_spec_link(dst_path, direction="<-", rel=rel, other_id=src_id, other_label=src_label, other_path=src_path)

    return {
        "status": "LINKED",
        "rel": rel,
        "from_id": src_id,
        "to_id": dst_id,
        "from_path": str(src_path),
        "to_path": str(dst_path),
    }, None


def _status_callout_for(status: str, *, branch: str = "", reviewed_sha: str = "", shipped: str = "") -> str | None:
    if status == "draft":
        return "> [!WIP] 修订中 | 增量修订进行中"
    if status == "ready":
        return "> [!DONE] 定稿封板 | 已锁定契约, 可交由 /agy-dev:swarm-run 执行"
    if status == "reviewed":
        bits = [p for p in (f"分支 {branch}" if branch else "", f"Reviewed: {reviewed_sha[:8]}" if reviewed_sha else "") if p]
        suffix = f" | {' · '.join(bits)}" if bits else ""
        return f"> [!WIP] 已审待发版{suffix}"
    if status == "shipped":
        suffix = f" | {shipped}" if shipped else ""
        return f"> [!SUCCESS] 已交付{suffix}"
    return None


def _load_repo_phrase_rules(cwd: Path) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
    """Detect whether cwd uses agy-dev validate_plugin phrasing rules."""
    val_py = cwd / "scripts" / "validate_plugin.py"
    if not val_py.is_file():
        return False, (), ()
    try:
        text = val_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False, (), ()
    if "BANNED_PHRASES" not in text or "STYLE_BANNED" not in text:
        return False, (), ()
    return True, BANNED_PHRASES_FALLBACK, STYLE_BANNED_FALLBACK


def check_template_snippet(cwd: Path, snippet_text: str) -> dict[str, Any]:
    """Check proposed template/copy snippet against target repo rules (graceful fallback for external repos)."""
    target = cwd.expanduser().resolve()
    has_agy_rules, banned_phrases, style_banned = _load_repo_phrase_rules(target)
    if has_agy_rules:
        violations: list[dict[str, Any]] = []
        in_code = False
        for lineno, line in enumerate(snippet_text.splitlines(), 1):
            if line.strip().startswith("```"):
                in_code = not in_code
            for phrase in banned_phrases:
                if phrase in line:
                    violations.append({"line": lineno, "rule": "banned_phrase", "match": phrase})
            for word in style_banned:
                if word in line:
                    violations.append({"line": lineno, "rule": "style_word", "match": word})
            if EMOJI_RE.search(line):
                violations.append({"line": lineno, "rule": "emoji", "match": "emoji"})
            if not in_code and "）**" in INLINE_CODE_RE.sub("", line):
                violations.append({"line": lineno, "rule": "cjk_paren_before_bold_close", "match": "）**"})
        return {
            "status": "FAIL" if violations else "PASS",
            "mode": "agy_dev_repo_rules",
            "violations": violations,
            "fix": (
                "Rewrite the proposed template snippet to remove banned phrases/style words before presenting to the user."
                if violations
                else ""
            ),
        }

    rule_docs: list[str] = []
    for rel in REPO_RULE_DOC_CANDIDATES:
        if (target / rel).is_file():
            rule_docs.append(rel)
    rules_dir = target / ".agents" / "rules"
    if rules_dir.is_dir():
        for p in sorted(rules_dir.glob("*.md")):
            rule_docs.append(p.relative_to(target).as_posix())
    return {
        "status": "PASS",
        "mode": "external_repo_advisory",
        "detected_rule_docs": rule_docs,
        "advisory": (
            f"External repo detected; review snippet against local rule doc(s): {', '.join(rule_docs)}."
            if rule_docs
            else "External repo detected with no local rule docs; no repository-specific phrase blockers applied."
        ),
        "violations": [],
    }


def _scan_downstream_markers(cwd: Path, markers: list[str], candidate_files: list[str]) -> dict[str, Any]:
    """Scan cwd for downstream consumers referencing old markers/symbols."""
    target = cwd.expanduser().resolve()
    cand_set = {c.replace("\\", "/").lstrip("./") for c in candidate_files if c.strip()}
    hits: dict[str, list[str]] = {m: [] for m in markers}
    unlisted: set[str] = set()
    if not target.is_dir() or not markers:
        return {"markers_scanned": len(markers), "hits": hits, "unlisted_downstream_files": []}

    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(target).parts
        if any(p in IGNORED_SCAN_DIRS for p in rel_parts):
            continue
        if path.stat().st_size > 512_000:
            continue
        rel = path.relative_to(target).as_posix()
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        text = raw.decode("utf-8", errors="replace")
        for m in markers:
            if m in text:
                hits[m].append(rel)
                if rel not in cand_set:
                    unlisted.add(rel)
    return {
        "markers_scanned": len(markers),
        "hits": hits,
        "unlisted_downstream_files": sorted(unlisted),
    }


def _extract_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = "__preamble__"
    sections[current] = []
    in_fence = False
    for line in lines:
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_fence = not in_fence
            sections[current].append(line)
            continue
        if not in_fence and s.startswith("## "):
            current = s
            sections.setdefault(current, [])
            continue
        sections[current].append(line)
    return sections


def _section_has_substance(lines: list[str]) -> bool:
    for ln in lines:
        s = ln.strip()
        if not s or s == "---" or s.startswith("<!--"):
            continue
        if any(pat in s for pat in TEMPLATE_PLACEHOLDER_PATTERNS):
            continue
        # Strip leading bullet marker
        content = re.sub(r"^(?:[-*+]|\d+\.)\s*", "", s).strip()
        if content and content not in ("()", "(无)", "无", "-", "..."):
            return True
    return False


def _extract_marked_snippets(text: str) -> list[str]:
    snippets: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if "<!-- agy-template-snippet -->" in lines[i]:
            i += 1
            if i < len(lines) and lines[i].strip().startswith("```"):
                i += 1
                buf: list[str] = []
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    buf.append(lines[i])
                    i += 1
                snippets.append("\n".join(buf))
        i += 1
    return snippets


def preflight_spec(
    *,
    ref: str,
    cwd: Path | None = None,
    snippet_text: str | None = None,
    probe: dict[str, Any] | None = None,
    require_cold_review: bool = False,
    cold_review_status: str = "",
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    project: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run deterministic 5-point finalization preflight shared by grill, rework, detail-done, and to-spec."""
    info, err = resolve_spec(
        ref, spec_root=spec_root, brain_root=brain_root, home=home, cwd=cwd, project=project
    )
    if err is not None or info is None:
        return None, err

    target_path = Path(str(info["path"])).resolve()
    raw_text = target_path.read_text(encoding="utf-8", errors="replace")
    human_zone, _, _ = split_human_and_footer(raw_text)
    kind = str(info.get("kind") or "spec")
    is_detail = kind == "detail"

    blockers: list[dict[str, str]] = []
    warnings: list[str] = []

    # 1. Unresolved questions, TODOs, draft details (main only), and template placeholders
    if int(info.get("unresolved_questions") or 0) > 0:
        blockers.append({
            "code": "UNRESOLVED_QUESTIONS",
            "message": f"Found {info['unresolved_questions']} unresolved > [!QUESTION] annotation(s).",
            "fix": "Resolve and remove all > [!QUESTION] blocks before finalization.",
        })
    if int(info.get("unresolved_todos") or 0) > 0:
        blockers.append({
            "code": "UNRESOLVED_TODOS",
            "message": f"Found {info['unresolved_todos']} unresolved TODO: item(s).",
            "fix": "Replace every list-leading TODO: item with concrete content before finalization.",
        })
    if not is_detail and info.get("draft_details"):
        topics = ", ".join(str(d.get("topic") or "") for d in info["draft_details"])
        blockers.append({
            "code": "DRAFT_DETAILS",
            "message": f"Found unfinalized draft detail page(s): {topics}.",
            "fix": "Finalize every detail page via 'detail-done' before finalizing the main Spec.",
        })

    non_fenced_human: list[str] = []
    in_fence = False
    for line in human_zone.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            non_fenced_human.append(line)

    # Scan placeholders in human_zone (excluding header comments)
    for line in non_fenced_human:
        if line.lstrip().startswith("<!--"):
            continue
        for pat in TEMPLATE_PLACEHOLDER_PATTERNS:
            if pat in line:
                blockers.append({
                    "code": "TEMPLATE_PLACEHOLDER",
                    "message": f"Template placeholder '{pat}' still remains in '{target_path.name}'.",
                    "fix": "Replace all template placeholders with concrete decisions before finalization.",
                })
                break

    sections = _extract_sections(human_zone.splitlines())
    is_to_spec = "## 1. 目标与范围" in sections

    if is_detail:
        required_secs = ("## 承接主 Spec 边界", "## 细化场景与行为")
    elif is_to_spec:
        required_secs = ("## 1. 目标与范围", "## 4. 输入资料与预期产出", "## 5. 验收与独立审校标准")
    else:
        required_secs = ("## 背景与痛点", "## 期望行为与场景")

    for req_sec in required_secs:
        if req_sec not in sections or not _section_has_substance(sections[req_sec]):
            blockers.append({
                "code": "MISSING_REQUIRED_SECTION",
                "message": f"Required section '{req_sec}' is missing or empty.",
                "fix": f"Fill substantive content under '{req_sec}' before finalization.",
            })

    if not is_detail and not is_to_spec:
        # Co-authored living Spec must include ## Agent 执行契约 when finalized under schema=2
        if info.get("schema") == CURRENT_SPEC_SCHEMA and "## Agent 执行契约" not in sections:
            blockers.append({
                "code": "MISSING_EXEC_CONTRACT",
                "message": "Living engineering Spec is missing '## Agent 执行契约' at finalization.",
                "fix": "Append '## Agent 执行契约' below human prose before recording status=ready.",
            })

    # 2. Spec hygiene: zero emoji; for living Spec & detail, zero source path leaks in human prose & halfwidth punct
    for idx, line in enumerate(non_fenced_human, 1):
        if EMOJI_RE.search(line):
            blockers.append({
                "code": "SPEC_EMOJI",
                "message": f"Emoji detected in '{target_path.name}' (human zone).",
                "fix": "Remove all emoji characters from the Spec.",
            })
            break

    if not is_to_spec:
        cur_sec = "__preamble__"
        in_f = False
        leak_hit = ""
        fw_hit = ""
        for line in human_zone.splitlines():
            s = line.strip()
            if s.startswith(("```", "~~~")):
                in_f = not in_f
                continue
            if in_f:
                continue
            if s.startswith("## "):
                cur_sec = s
                continue
            if cur_sec in ("## Agent 执行契约", "## 参考资料"):
                continue
            if s.startswith("<!--") or TOP_STATUS_RE.match(s):
                continue
            if not leak_hit:
                m = SOURCE_PATH_LEAK_RE.search(line)
                if m:
                    leak_hit = m.group(0).strip()
            if not fw_hit and FULLWIDTH_PUNCT_RE.search(line):
                fw_hit = FULLWIDTH_PUNCT_RE.search(line).group(0)  # type: ignore[union-attr]
        if leak_hit:
            blockers.append({
                "code": "SOURCE_PATH_LEAK",
                "message": f"Source path '{leak_hit}' leaked into human co-editing section '{cur_sec}'.",
                "fix": "Keep concrete source paths strictly inside '## Agent 执行契约' or '## 参考资料'.",
            })
        if fw_hit:
            blockers.append({
                "code": "SPEC_FULLWIDTH_PUNCT",
                "message": f"Fullwidth punctuation '{fw_hit}' found in living Spec/detail prose.",
                "fix": "Use halfwidth ASCII punctuation throughout living Spec prose.",
            })

    # 3. Proposed template snippet phrase check (scoped to explicit snippet(s), never raw human draft)
    eff_cwd = (cwd or Path.cwd()).expanduser().resolve()
    snippets_to_check: list[str] = []
    if snippet_text and snippet_text.strip():
        snippets_to_check.append(snippet_text)
    snippets_to_check.extend(_extract_marked_snippets(raw_text))
    snippet_reports: list[dict[str, Any]] = []
    for snip in snippets_to_check:
        rep = check_template_snippet(eff_cwd, snip)
        snippet_reports.append(rep)
        if rep["status"] != "PASS":
            blockers.append({
                "code": "SNIPPET_RULE_VIOLATION",
                "message": f"Proposed template snippet violates target repository rules: {rep['violations'][:5]}",
                "fix": rep.get("fix") or "Fix repository phrasing violations in the proposed template snippet.",
            })

    # 4 & 5. Probe-driven downstream reference scan, >=3 core files cold review trigger, and hard limit check
    core_file_count = 0
    needs_cold_review = False
    downstream_scan_status = "PENDING_VERIFICATION"
    downstream_report: dict[str, Any] | None = None

    if isinstance(probe, dict):
        cand_files = [str(x).strip() for x in (probe.get("candidate_files") or []) if str(x).strip()]
        markers = [str(x).strip() for x in (probe.get("symbols_or_markers") or []) if str(x).strip()]
        core_file_count = len(set(cand_files))
        needs_cold_review = bool(
            core_file_count >= 3
            or probe.get("cross_module")
            or probe.get("new_protocol_or_marker")
            or probe.get("public_contract_change")
        )
        if cand_files or markers:
            downstream_report = _scan_downstream_markers(eff_cwd, markers, cand_files)
            downstream_scan_status = "SCANNED"
            if downstream_report["unlisted_downstream_files"]:
                warnings.append(
                    "Downstream marker scan found references outside candidate_files: "
                    + ", ".join(downstream_report["unlisted_downstream_files"][:10])
                )
        else:
            warnings.append("Probe input has empty candidate_files/symbols_or_markers; downstream scan stays PENDING_VERIFICATION.")

        # 5. Hard numeric limits: external_limit requires verified source & variants_checked
        for lim in (probe.get("hard_limits") or []):
            if not isinstance(lim, dict):
                continue
            l_kind = str(lim.get("kind") or "").strip().lower()
            l_name = str(lim.get("name") or "unnamed_limit").strip()
            if l_kind == "external_limit":
                src = str(lim.get("source") or "").strip()
                if not src or lim.get("variants_checked") is False:
                    blockers.append({
                        "code": "UNVERIFIED_EXTERNAL_LIMIT",
                        "message": f"External hard limit '{l_name}' lacks verified source or full sibling-variant comparison.",
                        "fix": f"Verify '{l_name}' against authoritative source/runtime probe across all sibling variants, or mark as project_budget if self-chosen.",
                    })
    else:
        if not is_detail:
            warnings.append("No probe input supplied; downstream reference scan is marked PENDING_VERIFICATION.")

    if needs_cold_review and require_cold_review:
        cr = cold_review_status.strip().lower()
        if cr != "pass":
            blockers.append({
                "code": "COLD_REVIEW_REQUIRED" if not cr else "COLD_REVIEW_INCOMPLETE",
                "message": (
                    f"Spec triggers independent cold-eye pre-review (core_files={core_file_count}); "
                    f"cold_review_status='{cr or 'missing'}' cannot auto-pass."
                ),
                "fix": "Run a clean read-only independent pre-review against the current Spec version and resolve all blocking findings.",
            })

    fp = compute_detail_fingerprint(target_path) if is_detail else compute_spec_fingerprint(target_path)
    status_out = "PASS" if not blockers else "BLOCKED"
    result = {
        "status": status_out,
        "kind": kind,
        "spec_id": info.get("spec_id", ""),
        "path": str(target_path),
        "fingerprint": fp,
        "core_file_count": core_file_count,
        "needs_cold_review": needs_cold_review,
        "downstream_scan_status": downstream_scan_status,
        "downstream_scan": downstream_report,
        "snippet_checks": snippet_reports,
        "blockers": blockers,
        "warnings": warnings,
    }
    if blockers:
        result["fix"] = "Resolve all reported preflight blockers and re-run preflight before finalization."
    return result, None


def record_entry(
    *,
    ref: str,
    stage: str,
    branch: str = "",
    reviewed_sha: str = "",
    shipped: str = "",
    note: str = "",
    deferred: str = "",
    status: str | None = None,
    session_id: str | None = None,
    extra_sessions: list[str] | None = None,
    probe: dict[str, Any] | None = None,
    snippet_text: str | None = None,
    require_cold_review: bool = False,
    cold_review_status: str = "",
    spec_root: Path | None = None,
    brain_root: Path | None = None,
    home: Path | None = None,
    cwd: Path | None = None,
    project: str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Append a structured Dev Loop handoff entry and sync metadata/status safely."""
    guard = check_main_session_guard(env)
    if guard is not None:
        return None, guard
    if stage not in VALID_STAGES:
        return None, {
            "error": f"invalid --stage: '{stage}'",
            "fix": f"Choose --stage from: {', '.join(VALID_STAGES)}.",
        }
    if status and status not in VALID_STATUSES:
        return None, {
            "error": f"invalid --status: '{status}'",
            "fix": f"Choose --status from: {', '.join(VALID_STATUSES)}.",
        }

    sid, sid_err = resolve_session_id(session_id, env)
    if sid_err is not None:
        return None, sid_err

    info, err = resolve_spec(
        ref, spec_root=spec_root, brain_root=brain_root, home=home, cwd=cwd, project=project
    )
    if err is not None or info is None:
        return None, err

    if info.get("kind") == "detail":
        main_id = str(info.get("main_spec_id") or "")
        return None, {
            "error": f"cannot record stage '{stage}' on detail page '{ref}'",
            "code": "DETAIL_RECORD_FORBIDDEN",
            "fix": (
                f"Detail pages do not keep independent Dev Loop logs; finalize with 'detail-done --ref {ref}' "
                f"or record on the main Spec instead: --ref {main_id}"
                if main_id
                else f"Detail pages do not keep independent Dev Loop logs; finalize with 'detail-done --ref {ref}'."
            ),
        }

    spec_path = Path(str(info["path"])).resolve()
    text = spec_path.read_text(encoding="utf-8", errors="replace")
    human_zone, footer_body, _ = split_human_and_footer(text)

    # Determine lifecycle status update (never overwrite status during retro)
    eff_status: str | None = status or None
    if eff_status is None:
        if stage == "ship":
            eff_status = "shipped"
        elif stage == "run" and reviewed_sha.strip():
            eff_status = "reviewed"

    is_v2_schema = str(info.get("schema") or "") == CURRENT_SPEC_SCHEMA
    current_fp = compute_spec_fingerprint(spec_path)
    locked_fp = str(info.get("locked_fp") or "")
    entry_fp = ""
    meta_updates: dict[str, Any] = {}

    # Shared finalization preflight gate whenever transitioning to ready (fails without mutating file)
    if eff_status == "ready":
        pf_res, pf_err = preflight_spec(
            ref=str(spec_path),
            cwd=cwd,
            snippet_text=snippet_text,
            probe=probe,
            require_cold_review=require_cold_review,
            cold_review_status=cold_review_status,
            spec_root=spec_root,
            brain_root=brain_root,
            home=home,
            project=project,
        )
        if pf_err is not None:
            return None, pf_err
        if pf_res is not None and pf_res.get("status") != "PASS":
            return None, {
                "error": "Spec failed finalization preflight; original file and status were preserved.",
                "code": "FINALIZE_PREFLIGHT_FAILED",
                "blockers": pf_res.get("blockers", []),
                "warnings": pf_res.get("warnings", []),
                "fix": "Resolve all preflight blockers and re-run record --status ready.",
            }
        entry_fp = current_fp
        meta_updates["status"] = "ready"
        meta_updates["fp"] = current_fp
    elif reviewed_sha.strip() or eff_status == "reviewed":
        if is_v2_schema:
            if str(info.get("status") or "") == "draft" or not locked_fp:
                return None, {
                    "error": (
                        "unfinalized_spec: cannot record reviewed SHA or status on a draft/unfinalized v2 Spec."
                    ),
                    "code": "UNFINALIZED_SPEC",
                    "fix": "Finalize the Spec first via 'preflight' and 'record --stage grill --status ready'.",
                }
            if current_fp != locked_fp:
                return None, {
                    "error": (
                        f"spec_modified_after_finalize: current content fingerprint ({current_fp}) differs from "
                        f"finalized fingerprint ({locked_fp})."
                    ),
                    "code": "SPEC_MODIFIED_AFTER_FINALIZE",
                    "fix": "Re-run finalization preflight and 'record --stage rework --status ready' before recording a review.",
                }
        entry_fp = current_fp
        if eff_status:
            meta_updates["status"] = eff_status
    elif stage == "ship":
        if is_v2_schema and info.get("review_stale"):
            return None, {
                "error": (
                    f"stale_review_after_spec_change: Spec or details changed after review "
                    f"'{info.get('stale_reviewed_sha')}'."
                ),
                "code": "STALE_REVIEW_AFTER_SPEC_CHANGE",
                "fix": "Re-verify the Spec changes with a fresh review before recording ship.",
            }
        if eff_status:
            meta_updates["status"] = eff_status
    elif eff_status:
        meta_updates["status"] = eff_status

    callout = (
        _status_callout_for(eff_status, branch=branch.strip(), reviewed_sha=reviewed_sha.strip(), shipped=shipped.strip())
        if eff_status
        else None
    )

    # For retro, keep line 1 agy-source-sessions clean of retro session IDs so retro never self-ingests
    sessions_to_add: list[str] = []
    if stage != "retro":
        if extra_sessions:
            sessions_to_add.extend(extra_sessions)
        if sid:
            sessions_to_add.append(sid)

    updated_human = update_human_header_and_status(
        human_zone,
        add_sessions=sessions_to_add or None,
        meta_updates=meta_updates or None,
        new_status_callout=callout,
    )

    parsed = parse_footer(footer_body)
    entry_line = format_entry_line(
        stage=stage,
        session=sid,
        branch=branch.strip(),
        reviewed=reviewed_sha.strip(),
        shipped=shipped.strip(),
        fp=entry_fp,
        deferred=deferred.strip(),
        note=note.strip(),
    )
    parsed["entries"].append({"raw": entry_line})

    final_text = combine_human_and_footer(updated_human, render_footer(parsed))
    atomic_write_text(spec_path, final_text)

    updated_info = inspect_spec_file(spec_path, source=str(info.get("source") or "hub"))
    return {
        "status": "RECORDED",
        "spec_id": updated_info.get("spec_id", ""),
        "path": str(spec_path),
        "stage": stage,
        "spec_status": updated_info.get("status", ""),
        "fingerprint": updated_info.get("fingerprint", ""),
        "locked_fp": updated_info.get("locked_fp", ""),
        "reviewed_sha": updated_info.get("reviewed_sha", ""),
        "shipped_ref": updated_info.get("shipped_ref", ""),
        "source_sessions": updated_info.get("source_sessions", []),
    }, None


def list_specs(
    *,
    cwd: Path | None = None,
    project: str | None = None,
    all_projects: bool = False,
    spec_root: Path | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """List Specs in centralized hub for the current project or across all projects."""
    eff_root = resolve_spec_root(spec_root=spec_root, home=home)
    all_items = _scan_hub_specs(eff_root)
    target_project = "" if all_projects else detect_project_name(cwd=cwd, explicit_project=project)
    filtered = [item for item in all_items if not target_project or item.get("project") == target_project]
    specs = [
        {
            "spec_id": s["spec_id"],
            "project": s["project"],
            "slug": s["slug"],
            "dir_name": s["dir_name"],
            "status": s["status"],
            "reviewed_sha": s["reviewed_sha"],
            "shipped_ref": s["shipped_ref"],
            "unresolved_questions": s["unresolved_questions"],
            "unresolved_todos": s["unresolved_todos"],
            "draft_details_count": len(s.get("draft_details", [])),
            "path": s["path"],
        }
        for s in filtered
    ]
    return {
        "spec_root": str(eff_root),
        "project": target_project or "*",
        "count": len(specs),
        "specs": specs,
    }


def collect_spec_retro_sessions(
    spec_info: dict[str, Any],
    *,
    since_last_retro: bool = False,
    current_session_id: str = "",
) -> dict[str, Any]:
    """Collect deduplicated non-retro session UUIDs belonging strictly to this Spec (excluding links)."""
    entries: list[dict[str, str]] = list(spec_info.get("entries", []))
    retro_ids: set[str] = {
        e["session"].lower()
        for e in entries
        if e.get("stage") == "retro" and EXACT_UUID_RE.match(e.get("session", ""))
    }
    if current_session_id and EXACT_UUID_RE.match(current_session_id):
        retro_ids.add(current_session_id.lower())

    ordered: list[str] = []
    seen: set[str] = set()

    def _add(cand: str) -> None:
        low = cand.strip().lower()
        if EXACT_UUID_RE.match(low) and low not in retro_ids and low not in seen:
            seen.add(low)
            ordered.append(low)

    last_retro_idx = -1
    for idx, entry in enumerate(entries):
        if entry.get("stage") == "retro":
            last_retro_idx = idx

    excluded_pre_retro_ids: set[str] = set()
    if since_last_retro and last_retro_idx >= 0:
        for entry in entries[last_retro_idx + 1 :]:
            if entry.get("stage") != "retro":
                _add(entry.get("session", ""))
        all_prior: set[str] = set()
        for sid in spec_info.get("source_sessions", []):
            low = str(sid).strip().lower()
            if EXACT_UUID_RE.match(low):
                all_prior.add(low)
        for detail in spec_info.get("details", []):
            for sid in detail.get("source_sessions", []):
                low = str(sid).strip().lower()
                if EXACT_UUID_RE.match(low):
                    all_prior.add(low)
        for entry in entries[:last_retro_idx]:
            low = entry.get("session", "").strip().lower()
            if EXACT_UUID_RE.match(low):
                all_prior.add(low)
        excluded_pre_retro_ids = all_prior - seen - retro_ids
    else:
        for sid in spec_info.get("source_sessions", []):
            _add(str(sid))
        for detail in spec_info.get("details", []):
            for sid in detail.get("source_sessions", []):
                _add(str(sid))
        for entry in entries:
            if entry.get("stage") != "retro":
                _add(entry.get("session", ""))

    return {
        "session_ids": ordered,
        "excluded_retro_ids": sorted(retro_ids),
        "excluded_pre_retro_ids": sorted(excluded_pre_retro_ids),
        "since_last_retro": bool(since_last_retro and last_retro_idx >= 0),
    }


def _fail(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 2


def _parse_extra_sessions(raw: str) -> list[str]:
    return [tok.strip().lower() for tok in raw.split(",") if EXACT_UUID_RE.match(tok.strip())]


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for persistent Spec hub operations."""
    ap = argparse.ArgumentParser(
        description="Manage persistent AGY Specs across the Dev Loop (init, detail, detail-done, link, resolve, record, list)."
    )
    sub = ap.add_subparsers(dest="command")

    # init
    p_init = sub.add_parser("init", help="Create a new Spec in the centralized hub or custom path.")
    p_init.add_argument("--cwd", default=".", help="Working directory for project and Git repo detection.")
    p_init.add_argument("--project", default="", help="Override project directory name.")
    p_init.add_argument("--slug", default="", help="Readable English kebab-case slug (defaults to draft-<id>).")
    p_init.add_argument("--title", default="", help="Initial heading title.")
    p_init.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_init.add_argument("--brain-root", default="", help="Optional explicit brain dir for ID collision check.")
    p_init.add_argument("--path", default="", help="Explicit custom local .md path.")
    p_init.add_argument("--allow-in-repo", action="store_true", help="Allow default placement inside current Git repo.")
    p_init.add_argument("--session-id", default="", help="Override current conversation UUID.")
    p_init.add_argument("--source-sessions", default="", help="Comma-separated upstream UUIDs to preserve.")
    p_init.add_argument("--status", choices=VALID_STATUSES, default="draft", help="Initial Spec status.")
    p_init.add_argument("--template", choices=("grill", "to-spec", "empty"), default="grill", help="Initial template.")
    p_init.add_argument("--link", default="", help="Optional existing Spec ref to link bidirectionally.")
    p_init.add_argument("--rel", choices=VALID_RELS, default="extends", help="Link relation when --link is passed.")
    p_init.add_argument("--date", default="", help="Optional YYYY-MM-DD date prefix override.")

    # detail
    p_det = sub.add_parser("detail", help="Create or resume details/<topic>.md under a main Spec.")
    p_det.add_argument("--main", default="", help="Main Spec ref (8-char ID, slug, or path).")
    p_det.add_argument("--ref", default="", help="Alternative combined ref (<main-id>/details/<topic>).")
    p_det.add_argument("--topic", default="", help="Detail topic slug (e.g. auth-flow).")
    p_det.add_argument("--title", default="", help="Optional heading title for new detail page.")
    p_det.add_argument("--summary", default="", help="Optional context summary lines from main Spec.")
    p_det.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    p_det.add_argument("--project", default="", help="Optional project name.")
    p_det.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_det.add_argument("--brain-root", default="", help="Optional explicit brain dir.")
    p_det.add_argument("--session-id", default="", help="Override current conversation UUID.")
    p_det.add_argument("--register-main", action="store_true", help="Force registering status:draft in main Spec.")
    p_det.add_argument("--sidecar", "--no-touch-main", dest="sidecar", action="store_true", help="Do not touch main spec.md during grilling.")

    # detail-done
    p_dd = sub.add_parser("detail-done", help="Finalize a detail page and atomically sign back into main Spec.")
    p_dd.add_argument("--ref", default="", help="Detail ref (<main-id>/details/<topic> or path).")
    p_dd.add_argument("--main", default="", help="Main Spec ref (alternative to --ref).")
    p_dd.add_argument("--topic", default="", help="Detail topic (alternative to --ref).")
    p_dd.add_argument("--note", default="", help="One-line summary for main Spec handoff log.")
    p_dd.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    p_dd.add_argument("--project", default="", help="Optional project name.")
    p_dd.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_dd.add_argument("--brain-root", default="", help="Optional explicit brain dir.")
    p_dd.add_argument("--session-id", default="", help="Override current conversation UUID.")

    # link
    p_link = sub.add_parser("link", help="Create idempotent bidirectional links between two peer Specs.")
    p_link.add_argument("--from", dest="from_ref", required=True, help="New/source Spec ref.")
    p_link.add_argument("--to", dest="to_ref", required=True, help="Old/target Spec ref.")
    p_link.add_argument("--rel", choices=VALID_RELS, default="extends", help="Relation type.")
    p_link.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    p_link.add_argument("--project", default="", help="Optional project name.")
    p_link.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_link.add_argument("--brain-root", default="", help="Optional explicit brain dir.")

    # resolve
    p_res = sub.add_parser("resolve", help="Resolve a Spec or detail page by ID, slug, UUID, or path.")
    p_res.add_argument("--ref", default="", help="8-char ID, slug, <id>/details/<topic>, UUID, or path.")
    p_res.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    p_res.add_argument("--project", default="", help="Optional project name.")
    p_res.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_res.add_argument("--brain-root", default="", help="Optional explicit brain dir.")

    # record
    p_rec = sub.add_parser("record", help="Append a Dev Loop handoff entry and sync status/sessions.")
    p_rec.add_argument("--ref", required=True, help="Target Spec ref.")
    p_rec.add_argument("--stage", choices=VALID_STAGES, required=True, help="Dev Loop stage.")
    p_rec.add_argument("--branch", default="", help="Git branch name.")
    p_rec.add_argument("--reviewed-sha", default="", help="Blind-reviewed commit SHA.")
    p_rec.add_argument("--shipped", default="", help="Shipped commit SHA, tag, or PR link.")
    p_rec.add_argument("--note", default="", help="Concise one-line handoff note.")
    p_rec.add_argument("--deferred", default="", help="Optional deferred exemptions summary to carry into ship preflight.")
    p_rec.add_argument("--status", choices=VALID_STATUSES, default="", help="Optional explicit lifecycle status.")
    p_rec.add_argument("--probe-file", default="", help="Optional probe JSON file for finalization preflight.")
    p_rec.add_argument("--snippet-file", default="", help="Optional proposed template snippet file for preflight.")
    p_rec.add_argument("--require-cold-review", action="store_true", help="Enforce cold-review gate when triggered.")
    p_rec.add_argument("--cold-review-status", default="", help="Result of independent cold-eye pre-review (pass/fail/timeout).")
    p_rec.add_argument("--session-id", default="", help="Override current conversation UUID.")
    p_rec.add_argument("--extra-sessions", default="", help="Comma-separated upstream UUIDs (e.g. from checkpoint).")
    p_rec.add_argument("--cwd", default=".", help="Working directory for project disambiguation.")
    p_rec.add_argument("--project", default="", help="Optional project name.")
    p_rec.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_rec.add_argument("--brain-root", default="", help="Optional explicit brain dir.")

    # preflight
    p_pf = sub.add_parser("preflight", help="Run shared deterministic 5-point finalization preflight.")
    p_pf.add_argument("--ref", required=True, help="Target Spec or detail ref.")
    p_pf.add_argument("--cwd", default=".", help="Target repository directory for rule/downstream checks.")
    p_pf.add_argument("--project", default="", help="Optional project name.")
    p_pf.add_argument("--spec-root", default="", help="Override centralized Spec root.")
    p_pf.add_argument("--brain-root", default="", help="Optional explicit brain dir.")
    p_pf.add_argument("--probe-file", default="", help="Optional JSON probe file (candidate_files, symbols_or_markers, hard_limits).")
    p_pf.add_argument("--probe-json", default="", help="Optional inline JSON probe payload.")
    p_pf.add_argument("--snippet-file", default="", help="Optional proposed template snippet file.")
    p_pf.add_argument("--snippet", default="", help="Optional inline proposed template snippet.")
    p_pf.add_argument("--require-cold-review", action="store_true", help="Block if cold-eye pre-review is required and not pass.")
    p_pf.add_argument("--cold-review-status", default="", help="Status of cold-eye pre-review (pass/fail/timeout).")

    # check-snippet
    p_cs = sub.add_parser("check-snippet", help="Pre-check a proposed template snippet against target repo phrasing rules.")
    p_cs.add_argument("--cwd", default=".", help="Target repository directory.")
    p_cs.add_argument("--file", dest="snippet_file", default="", help="Snippet file path.")
    p_cs.add_argument("--text", default="", help="Inline snippet text.")

    # list
    p_list = sub.add_parser("list", help="List Specs in the centralized hub.")
    p_list.add_argument("--cwd", default=".", help="Working directory for project detection.")
    p_list.add_argument("--project", default="", help="Explicit project name.")
    p_list.add_argument("--all-projects", action="store_true", help="List Specs across all projects.")
    p_list.add_argument("--spec-root", default="", help="Override centralized Spec root.")

    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not args.command:
        return _fail({
            "error": "missing subcommand",
            "fix": "Run with one of: init, detail, detail-done, link, resolve, record, list (or --help).",
        })

    def _opt_path(raw: str) -> Path | None:
        return Path(raw).expanduser() if raw.strip() else None

    try:
        if args.command == "init":
            res, err = init_spec(
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
                slug=args.slug.strip() or None,
                title=args.title.strip() or None,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                custom_path=_opt_path(args.path),
                allow_in_repo=args.allow_in_repo,
                session_id=args.session_id.strip() or None,
                extra_sessions=_parse_extra_sessions(args.source_sessions),
                status=args.status,
                template=args.template,
                link_to=args.link.strip() or None,
                rel=args.rel,
                date_str=args.date.strip() or None,
            )
        elif args.command == "detail":
            main_ref = args.main.strip()
            topic = args.topic.strip()
            if args.ref.strip():
                cleaned = re.sub(r"^Spec:\s*", "", args.ref.strip(), flags=re.I).strip()
                m = DETAIL_REF_RE.match(cleaned)
                if not m:
                    return _fail({
                        "error": f"invalid --ref for detail: '{args.ref}'",
                        "fix": "Pass --ref <main-id>/details/<topic> or --main <main-id> --topic <topic>.",
                    })
                main_ref, topic = m.group(1), m.group(2)
            if not main_ref or not topic:
                return _fail({
                    "error": "missing --main/--topic or --ref <main-id>/details/<topic>",
                    "fix": "Pass --main <main-id> --topic <topic> or --ref <main-id>/details/<topic>.",
                })
            reg_flag: bool | None = None
            if args.sidecar:
                reg_flag = False
            elif args.register_main:
                reg_flag = True
            res, err = create_or_resume_detail(
                main_ref=main_ref,
                topic=topic,
                title=args.title.strip() or None,
                summary=args.summary.strip() or None,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
                session_id=args.session_id.strip() or None,
                register_main=reg_flag,
            )
        elif args.command == "detail-done":
            res, err = finalize_detail(
                ref=args.ref.strip() or None,
                main_ref=args.main.strip() or None,
                topic=args.topic.strip() or None,
                note=args.note,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
                session_id=args.session_id.strip() or None,
            )
        elif args.command == "link":
            res, err = link_specs(
                from_ref=args.from_ref,
                to_ref=args.to_ref,
                rel=args.rel,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
            )
        elif args.command == "resolve":
            res, err = resolve_spec(
                args.ref,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
            )
        elif args.command == "record":
            probe_data: dict[str, Any] | None = None
            if args.probe_file.strip():
                try:
                    loaded_probe = json.loads(Path(args.probe_file).read_text(encoding="utf-8"))
                    if not isinstance(loaded_probe, dict):
                        raise ValueError("probe payload must be a JSON object")
                    probe_data = loaded_probe
                except (json.JSONDecodeError, ValueError) as exc:
                    return _fail({
                        "error": f"invalid --probe-file JSON: {exc}",
                        "code": "INVALID_PROBE_JSON",
                        "fix": "Pass a valid JSON object file to --probe-file.",
                    })
            snip_text = Path(args.snippet_file).read_text(encoding="utf-8") if args.snippet_file.strip() else None
            res, err = record_entry(
                ref=args.ref,
                stage=args.stage,
                branch=args.branch,
                reviewed_sha=args.reviewed_sha,
                shipped=args.shipped,
                note=args.note,
                deferred=args.deferred,
                status=args.status.strip() or None,
                session_id=args.session_id.strip() or None,
                extra_sessions=_parse_extra_sessions(args.extra_sessions),
                probe=probe_data,
                snippet_text=snip_text,
                require_cold_review=args.require_cold_review,
                cold_review_status=args.cold_review_status,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
            )
        elif args.command == "preflight":
            probe_data = None
            if args.probe_file.strip():
                try:
                    loaded_probe = json.loads(Path(args.probe_file).read_text(encoding="utf-8"))
                    if not isinstance(loaded_probe, dict):
                        raise ValueError("probe payload must be a JSON object")
                    probe_data = loaded_probe
                except (json.JSONDecodeError, ValueError) as exc:
                    return _fail({
                        "error": f"invalid --probe-file JSON: {exc}",
                        "code": "INVALID_PROBE_JSON",
                        "fix": "Pass a valid JSON object file to --probe-file.",
                    })
            elif args.probe_json.strip():
                try:
                    loaded_probe = json.loads(args.probe_json)
                    if not isinstance(loaded_probe, dict):
                        raise ValueError("probe payload must be a JSON object")
                    probe_data = loaded_probe
                except (json.JSONDecodeError, ValueError) as exc:
                    return _fail({
                        "error": f"invalid --probe-json: {exc}",
                        "code": "INVALID_PROBE_JSON",
                        "fix": "Pass a valid JSON object string to --probe-json.",
                    })
            snip_text = (
                Path(args.snippet_file).read_text(encoding="utf-8")
                if args.snippet_file.strip()
                else (args.snippet if args.snippet.strip() else None)
            )
            res, err = preflight_spec(
                ref=args.ref,
                cwd=Path(args.cwd),
                snippet_text=snip_text,
                probe=probe_data,
                require_cold_review=args.require_cold_review,
                cold_review_status=args.cold_review_status,
                spec_root=_opt_path(args.spec_root),
                brain_root=_opt_path(args.brain_root),
                project=args.project.strip() or None,
            )
            if err is None and res is not None and res.get("status") != "PASS":
                return _fail(res)
        elif args.command == "check-snippet":
            snip_text = (
                Path(args.snippet_file).read_text(encoding="utf-8")
                if args.snippet_file.strip()
                else args.text
            )
            res = check_template_snippet(Path(args.cwd), snip_text)
            err = None
            if res.get("status") != "PASS":
                return _fail(res)
        elif args.command == "list":
            res = list_specs(
                cwd=Path(args.cwd),
                project=args.project.strip() or None,
                all_projects=args.all_projects,
                spec_root=_opt_path(args.spec_root),
            )
            err = None
        else:
            return _fail({"error": f"unknown command: {args.command}", "fix": "Run with --help."})
    except OSError as exc:
        return _fail({
            "error": f"filesystem error: {exc}",
            "code": "FS_ERROR",
            "fix": "Verify directory permissions, disk space, and target path accessibility.",
        })

    if err is not None:
        return _fail(err)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
