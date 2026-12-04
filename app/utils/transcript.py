"""Transcript parsing and call channel inference helpers."""

from __future__ import annotations

import re

_SPEAKER_LINE = re.compile(r"^(caller|agent|system)\s*:\s*(.*)$", re.IGNORECASE)


def parse_transcript(raw: str | None) -> list[dict[str, object]]:
    """Parse newline-delimited `speaker: text` transcripts into structured turns."""
    if not raw or not raw.strip():
        return []

    turns: list[dict[str, object]] = []
    for line in raw.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        match = _SPEAKER_LINE.match(cleaned)
        if match:
            turns.append(
                {
                    "index": len(turns) + 1,
                    "speaker": match.group(1).lower(),
                    "text": match.group(2).strip(),
                }
            )
        elif turns:
            turns[-1]["text"] = f"{turns[-1]['text']}\n{cleaned}".strip()
        else:
            turns.append({"index": 1, "speaker": "unknown", "text": cleaned})
    return turns


def infer_channel(call_id: str, room_name: str | None) -> str:
    cid = (call_id or "").lower()
    room = (room_name or "").lower()
    if cid.startswith("exotel-sim"):
        return "exotel_sim"
    if cid.startswith("exotel-"):
        return "phone_exotel"
    if "-sipprod-" in cid or "-sipprod-" in room:
        return "sip_prod"
    if "-siptest-" in cid or "-siptest-" in room or "sip-" in room:
        return "sip_test"
    return "web_livekit"


def transcript_preview(raw: str | None, max_chars: int = 160) -> str | None:
    if not raw:
        return None
    turns = parse_transcript(raw)
    caller_lines = [str(t["text"]) for t in turns if t["speaker"] == "caller" and t["text"]]
    snippet = caller_lines[0] if caller_lines else str(turns[0]["text"] if turns else raw)
    snippet = " ".join(snippet.split())
    if len(snippet) <= max_chars:
        return snippet
    return snippet[: max_chars - 1].rstrip() + "…"
