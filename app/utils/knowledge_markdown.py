"""Parse and render temple knowledgebase Markdown compatible with `rag-ingest`.

Format conventions (matching `ai-telugu-voice-agent/services/rag-ingest/app/chunker.py`):
- Optional YAML frontmatter block (`temple`, `slug`, `language`, `kind`).
- Each `## Heading` section can contain:
  - `> ...`   Ready spoken answer
  - `~ ...`   Spoken topic name
  - `? ...`   Example caller questions (for embedding enrichment)
  - `Q: q1 | q2` followed by `A: answer`   Exact Q&A pairs
  - Body text
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_ANSWER = re.compile(r"^>\s?(.*)$")
_TOPIC = re.compile(r"^~\s?(.*)$")
_ASKS = re.compile(r"^\?\s?(.*)$")
_QA_Q = re.compile(r"^Q:\s*(.*)$")
_QA_A = re.compile(r"^A:\s*(.*)$")


@dataclass
class ParsedEntry:
    heading: str
    topic: str | None = None
    ready_answer: str | None = None
    example_asks: list[str] = field(default_factory=list)
    qa_pairs: list[dict[str, object]] = field(default_factory=list)
    content: str = ""


def parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER.match(raw)
    if not match:
        return {}, raw
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip("\"'")
    return meta, raw[match.end() :]


def parse_knowledge_markdown(raw: str) -> tuple[dict[str, str], list[ParsedEntry]]:
    """Parse a knowledgebase Markdown document into (frontmatter, entries)."""
    meta, body = parse_frontmatter(raw.lstrip("\ufeff"))

    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_lines: list[str] = []

    for line in body.splitlines():
        if m := _HEADING.match(line):
            if current_lines and any(p.strip() for p in current_lines):
                sections.append((current_heading, current_lines))
            current_heading = m.group(2).strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_lines and any(p.strip() for p in current_lines):
        sections.append((current_heading, current_lines))

    entries: list[ParsedEntry] = []
    for heading, lines in sections:
        if not heading:
            continue
        answers: list[str] = []
        topics: list[str] = []
        asks: list[str] = []
        qa: list[dict[str, object]] = []
        rest: list[str] = []

        for line in lines:
            if m := _QA_Q.match(line):
                qa.append(
                    {
                        "q": [v.strip() for v in m.group(1).split("|") if v.strip()],
                        "a": "",
                    }
                )
            elif (m := _QA_A.match(line)) and qa and not qa[-1]["a"]:
                qa[-1]["a"] = m.group(1).strip()
            elif m := _ANSWER.match(line):
                val = m.group(1).strip()
                if val:
                    answers.append(val)
            elif m := _TOPIC.match(line):
                val = m.group(1).strip()
                if val:
                    topics.append(val)
            elif m := _ASKS.match(line):
                val = m.group(1).strip()
                if val:
                    asks.append(val)
            else:
                rest.append(line)

        valid_qa = [p for p in qa if p["q"] and p["a"]]
        entries.append(
            ParsedEntry(
                heading=heading,
                topic=" ".join(topics) if topics else None,
                ready_answer=" ".join(answers) if answers else None,
                example_asks=asks,
                qa_pairs=valid_qa,
                content="\n".join(rest).strip(),
            )
        )

    return meta, entries


def render_knowledge_markdown(
    *,
    slug: str,
    title: str,
    kind: str = "temple",
    language: str = "te",
    entries: list[dict[str, object]],
) -> str:
    """Render structured knowledge entries back into rag-ingest Markdown."""
    lines: list[str] = [
        "---",
        f"temple: {title}",
        f"slug: {slug}",
        f"language: {language}",
    ]
    if kind == "general":
        lines.append("kind: general")
    lines.append("---")
    lines.append("")

    for entry in entries:
        if entry.get("active") is False:
            continue
        heading = str(entry.get("heading") or "").strip()
        if not heading:
            continue
        lines.append(f"## {heading}")
        topic = str(entry.get("topic") or "").strip()
        if topic:
            lines.append(f"~ {topic}")
        ready = str(entry.get("ready_answer") or "").strip()
        if ready:
            lines.append(f"> {ready}")
        for ask in entry.get("example_asks") or []:
            ask_s = str(ask).strip()
            if ask_s:
                lines.append(f"? {ask_s}")
        for pair in entry.get("qa_pairs") or []:
            qs = [str(q).strip() for q in (pair.get("q") or []) if str(q).strip()]
            ans = str(pair.get("a") or "").strip()
            if qs and ans:
                lines.append(f"Q: {' | '.join(qs)}")
                lines.append(f"A: {ans}")
        content = str(entry.get("content") or "").strip()
        if content:
            if (
                topic
                or ready
                or entry.get("example_asks")
                or entry.get("qa_pairs")
            ):
                lines.append("")
            lines.append(content)
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
