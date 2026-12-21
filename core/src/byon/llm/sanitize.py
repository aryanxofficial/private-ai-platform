"""Clean model prose before it reaches the user.

Some models emit reasoning or narration ("Okay, let's see...", "<think>...</think>") even
with thinking disabled. The planner is immune (its output is schema-constrained JSON) and
database answers no longer use model prose at all (D18). This filter covers the prose
paths that remain, such as document answers in M2.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

THINK_BLOCK = re.compile(r"<think>.*?</think>\s*", re.S | re.I)
OPEN_THINK = re.compile(r"<think>.*\Z", re.S | re.I)
NARRATION = re.compile(
    r"^\s*(?:okay|ok|alright|all right|hmm+|so|well|let me|let's|let us|i need to|i will|"
    r"i'll|first,? i|now,? i|looking at|"
    r"based on the (?:data|results) (?:provided|given),? i)\b[^.!?\n]*[.!?:]*\s*",
    re.I,
)
HEAD_CHARS = 240


def clean_head(text: str) -> str:
    text = THINK_BLOCK.sub("", text)
    text = OPEN_THINK.sub("", text)
    previous = None
    while previous != text:  # drop narration sentences at the start, one at a time
        previous = text
        text = NARRATION.sub("", text, count=1)
    return text.lstrip()


async def sanitize_stream(pieces: AsyncIterator[str]) -> AsyncIterator[str]:
    """Buffers the first ~240 characters to clean the opening, then streams the rest,
    still removing any complete <think> blocks."""
    head: list[str] = []
    size = 0
    async for piece in pieces:
        if head is not None and size < HEAD_CHARS:
            head.append(piece)
            size += len(piece)
            if size < HEAD_CHARS:
                continue
            cleaned = clean_head("".join(head))
            head = []
            size = HEAD_CHARS
            if cleaned:
                yield cleaned
            continue
        cleaned_piece = THINK_BLOCK.sub("", piece)
        if cleaned_piece:
            yield cleaned_piece
    if head:
        cleaned = clean_head("".join(head))
        if cleaned:
            yield cleaned
