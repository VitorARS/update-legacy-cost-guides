"""Resolve renamed price vars by locating the original paragraph in the payload."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

PRICE_VAR_RE = re.compile(
    r"\$("
    r"[A-Za-z0-9]+(?:(?:\\_|_|-)[A-Za-z0-9]+)*"
    r")\.(min|max|average)"
)
COSTFIELD_RE = re.compile(
    r'\{costField type="([^"]+)" variable="([^"]+)" value="(min|max|average)"\}'
)
REFERENCES_WIDGET_RE = re.compile(r'\{references value="\d+"\}')
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
BOLD_ITALIC_RE = re.compile(r"\*{1,2}([^*]+)\*{1,2}")
ESCAPED_FOOTNOTE_RE = re.compile(r"\\\[(\d+)\\\]")
INLINE_FOOTNOTE_RE = re.compile(r"(?<=\S)\[(\d+)\]")
WHITESPACE_RE = re.compile(r"\s+")
# Collapse holes left after stripping price vars: "from  to" / "around ."
STRIP_HOLES_RE = re.compile(
    r"\b(from|to|between|and|around|of|near)\s*(?=(?:from|to|between|and|around|,|\.|$))",
    re.I,
)


@dataclass(frozen=True)
class ContextRemap:
    docs_slug: str
    payload_variable: str
    payload_type: str
    needle: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ContextResolveError:
    docs_slug: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def strip_to_plain(text: str) -> str:
    """Remove Docs/markdown/payload markup; keep readable words for matching."""
    text = PRICE_VAR_RE.sub(" ", text)
    text = COSTFIELD_RE.sub(" ", text)
    text = REFERENCES_WIDGET_RE.sub(" ", text)
    text = ESCAPED_FOOTNOTE_RE.sub(" ", text)
    text = INLINE_FOOTNOTE_RE.sub(" ", text)
    text = LINK_RE.sub(r"\1", text)
    text = BOLD_ITALIC_RE.sub(r"\1", text)
    text = text.replace("\\_", "_")
    text = WHITESPACE_RE.sub(" ", text)
    # drop leftover connector words glued to holes after var stripping
    prev = None
    while prev != text:
        prev = text
        text = STRIP_HOLES_RE.sub(" ", text)
        text = WHITESPACE_RE.sub(" ", text)
    return text.strip(" ,;:-")


def _word_windows(words: list[str], sizes: tuple[int, ...]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for size in sizes:
        if len(words) < size:
            continue
        starts = {0, max(0, (len(words) - size) // 2), max(0, len(words) - size)}
        for start in sorted(starts):
            chunk = " ".join(words[start : start + size])
            if len(chunk) < 24:
                continue
            if chunk not in seen:
                seen.add(chunk)
                out.append(chunk)
    return out


def candidate_needles(text: str) -> list[str]:
    """Longest-first plain-text needles for payload search retries."""
    plain = strip_to_plain(text)
    if not plain:
        return []

    needles: list[str] = []
    seen: set[str] = set()

    def add(n: str) -> None:
        n = WHITESPACE_RE.sub(" ", n).strip(" ,;:-")
        if len(n) < 24 or n in seen:
            return
        seen.add(n)
        needles.append(n)

    add(plain)
    for part in re.split(r"(?<=[.!?])\s+", plain):
        add(part)
    for part in plain.split(","):
        add(part)
    for window in _word_windows(plain.split(), sizes=(16, 12, 10, 8, 6)):
        add(window)

    needles.sort(key=len, reverse=True)
    return needles


def payload_paragraphs(payload: str) -> list[tuple[str, str]]:
    """List of (plain_paragraph, original_paragraph) for matching."""
    out: list[tuple[str, str]] = []
    for para in payload.split("\n"):
        if not para.strip():
            continue
        plain = strip_to_plain(para)
        if plain:
            out.append((plain, para))
    return out


def unique_cost_field_variable(paragraph: str) -> tuple[str, str] | None:
    """
    If paragraph has exactly one distinct costField variable slug, return (type, variable).
    min/max/average do not count as separate variables.
    """
    found: dict[str, str] = {}
    for m in COSTFIELD_RE.finditer(paragraph):
        field_type, variable, _value = m.group(1), m.group(2), m.group(3)
        if variable in found and found[variable] != field_type:
            return None
        found.setdefault(variable, field_type)
    if len(found) != 1:
        return None
    variable, field_type = next(iter(found.items()))
    return field_type, variable


def resolve_by_context(
    docs_slug: str,
    context_text: str,
    payload: str,
) -> tuple[tuple[str, str] | None, ContextRemap | None, ContextResolveError | None]:
    """
    Try to map a missing Docs slug to the payload variable used in the same paragraph.

    Returns ( (type, variable) | None, remap|None, error|None ).
    """
    needles = candidate_needles(context_text)
    if not needles:
        err = ContextResolveError(
            docs_slug=docs_slug,
            message=(
                f'context resolve failed for "{docs_slug}": '
                "no plain-text needle available"
            ),
        )
        return None, None, err

    paragraphs = payload_paragraphs(payload)
    last_reason = "no plain-text needle matched payload"

    for needle in needles:
        hits = [(plain, original) for plain, original in paragraphs if needle in plain]
        if not hits:
            preview = needle if len(needle) <= 60 else needle[:60] + "…"
            last_reason = f"needle not found ({preview!r})"
            continue
        if len(hits) > 1:
            last_reason = f"needle matched {len(hits)} paragraphs (ambiguous)"
            continue

        _plain, paragraph = hits[0]
        unique = unique_cost_field_variable(paragraph)
        if unique is None:
            vars_found = sorted({m.group(2) for m in COSTFIELD_RE.finditer(paragraph)})
            if not vars_found:
                last_reason = "matched paragraph has 0 costField variables"
            else:
                last_reason = (
                    f"matched paragraph has {len(vars_found)} costField variables "
                    f"({', '.join(vars_found)}); need exactly 1"
                )
            continue

        field_type, variable = unique
        remap = ContextRemap(
            docs_slug=docs_slug,
            payload_variable=variable,
            payload_type=field_type,
            needle=needle,
            message=(
                f'context remap "{docs_slug}" → variable="{variable}" '
                f'(type="{field_type}")'
            ),
        )
        return (field_type, variable), remap, None

    err = ContextResolveError(
        docs_slug=docs_slug,
        message=f'context resolve failed for "{docs_slug}": {last_reason}',
    )
    return None, None, err
