"""Markdown documents -> section-sized chunks (architecture §4.4).

Documents start with YAML front matter (doc_ref, title, version). Each heading starts a
chunk; long sections are split on paragraph boundaries so a chunk stays around 300 tokens.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import yaml

MAX_CHUNK_CHARS = 1200  # ~300 tokens


class DocumentFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    doc_ref: str
    title: str
    version: str
    sha256: str
    chunks: list[tuple[str, str]]  # (section, content)


def _split_long(section: str, text: str) -> list[tuple[str, str]]:
    if len(text) <= MAX_CHUNK_CHARS:
        return [(section, text)]
    parts: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", text):
        if current and len(current) + len(para) > MAX_CHUNK_CHARS:
            parts.append(current.strip())
            current = ""
        current += para + "\n\n"
    if current.strip():
        parts.append(current.strip())
    return [(section if i == 0 else f"{section} (part {i + 1})", p) for i, p in enumerate(parts)]


def parse_markdown(raw: str) -> ParsedDocument:
    match = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", raw, re.S)
    if not match:
        raise DocumentFormatError("missing YAML front matter")
    meta = yaml.safe_load(match.group(1)) or {}
    for key in ("doc_ref", "title"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise DocumentFormatError(f"front matter needs {key}")
    chunks: list[tuple[str, str]] = []
    section = "Introduction"
    lines: list[str] = []
    for line in match.group(2).splitlines():
        heading = re.match(r"^#{2,4}\s+(.+)$", line)
        if heading or line.startswith("# "):
            if "".join(lines).strip():
                chunks.extend(_split_long(section, "\n".join(lines).strip()))
            lines = []
            if heading:
                section = heading.group(1).strip()
            continue
        lines.append(line)
    if "".join(lines).strip():
        chunks.extend(_split_long(section, "\n".join(lines).strip()))
    if not chunks:
        raise DocumentFormatError("document has no content")
    return ParsedDocument(
        doc_ref=meta["doc_ref"].strip(),
        title=meta["title"].strip(),
        version=str(meta.get("version", "")),
        sha256=hashlib.sha256(raw.encode()).hexdigest(),
        chunks=chunks,
    )
