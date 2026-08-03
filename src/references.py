"""Convert Docs footnote markers into payload reference widgets."""

from __future__ import annotations

import re

# Markdown export form: \[7\]
ESCAPED_FOOTNOTE_RE = re.compile(r"\\\[(\d+)\\\]")

# Docs API / plain text inline citation: word[7] — not bibliography lines that start with [7]
INLINE_FOOTNOTE_RE = re.compile(r"(?<=\S)\[(\d+)\]")


def convert_references(text: str) -> str:
    text = ESCAPED_FOOTNOTE_RE.sub(r'{references value="\1"}', text)
    text = INLINE_FOOTNOTE_RE.sub(r'{references value="\1"}', text)
    return text
