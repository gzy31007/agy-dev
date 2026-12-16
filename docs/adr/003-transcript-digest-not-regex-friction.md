# ADR 003: Dehydrate Transcripts Structurally Instead of Regex Friction Extraction

- Status: active
- Context: Heuristic regexes for matching review rejections, negated passes, and raw UUIDs in AGY transcripts required repeated hotfixes while still missing subtle verify failures, soft user-correction loops, and pulling unrelated UUIDs quoted inside issues or command outputs.
- Decision: `skills/swarm-retro/scripts/digest_transcript.py` performs zero-regex semantic classification: it discovers child sessions solely from structured collaboration records (`/swarm add`, `invoke_subagent`, `SYSTEM_MESSAGE` senders, agent message recipients, and `--extra-ids`), mechanically dehydrates each session into per-session files under `<appData>/brain/<conversation-id>/scratch/retro-digest/`, and delegates both hard and soft friction analysis to 1–4 read-only `Hydrogen Medium` `/swarm` readers.
- Consequences: Friction detection stays resilient across prompt wording changes and captures implicit rework without repo writes. Future contributors add structural format support only and keep semantic regex heuristics out of the script.
