"""Parse Google Docs / Sheets URLs and fetch a Docs tab as markdown."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from google_auth import docs_service

DOC_ID_RE = re.compile(r"/document/d/([a-zA-Z0-9_-]+)")


def parse_docs_url(url: str) -> tuple[str, str | None]:
    """Return (document_id, tab_id_or_None). tab from ?tab=t.xxx."""
    parsed = urlparse(url)
    m = DOC_ID_RE.search(parsed.path)
    if not m:
        raise ValueError(f"Not a Google Docs URL: {url}")
    doc_id = m.group(1)
    qs = parse_qs(parsed.query)
    tab = None
    if "tab" in qs and qs["tab"]:
        tab = qs["tab"][0]
    return doc_id, tab


def _iter_tabs(tabs: list | None):
    for tab in tabs or []:
        yield tab
        yield from _iter_tabs(tab.get("childTabs"))


def _find_tab(document: dict, tab_id: str | None) -> dict:
    tabs = list(_iter_tabs(document.get("tabs")))
    if not tabs:
        raise LookupError("Document has no tabs")
    if tab_id is None:
        return tabs[0]
    for tab in tabs:
        if tab.get("tabProperties", {}).get("tabId") == tab_id:
            return tab
    raise LookupError(f"Tab {tab_id!r} not found in document")


def _format_span(text: str, *, bold: bool, italic: bool) -> str:
    """Wrap bold/italic with markers outside leading/trailing whitespace."""
    if not text:
        return text
    lead_len = len(text) - len(text.lstrip(" \t"))
    trail_len = len(text) - len(text.rstrip(" \t"))
    lead = text[:lead_len]
    trail = text[len(text) - trail_len :] if trail_len else ""
    mid = text[lead_len : len(text) - trail_len if trail_len else None]
    if not mid:
        return text
    if italic:
        mid = f"*{mid}*"
    if bold:
        mid = f"**{mid}**"
    return f"{lead}{mid}{trail}"


def _paragraph_text(paragraph: dict) -> str:
    """Render a paragraph's text runs as markdown (merge adjacent same-URL links)."""
    chunks: list[tuple[str, str | None, bool, bool]] = []
    # (text, link_url, bold, italic)

    for el in paragraph.get("elements") or []:
        tr = el.get("textRun")
        if not tr:
            continue
        content = tr.get("content") or ""
        if not content:
            continue
        style = tr.get("textStyle") or {}
        link = (style.get("link") or {}).get("url")
        bold = bool(style.get("bold"))
        italic = bool(style.get("italic"))
        chunks.append((content, link, bold, italic))

    if not chunks:
        return ""

    meaningful = [(t, l, b, i) for t, l, b, i in chunks if t.strip() and t != "\n"]
    all_bold = bool(meaningful) and all(b for _t, _l, b, _i in meaningful)
    all_italic = bool(meaningful) and all(i for _t, _l, _b, i in meaningful)

    # Merge consecutive chunks: same link URL, or same marks with no link
    merged: list[tuple[str, str | None, bool, bool]] = []
    for text, link, bold, italic in chunks:
        if not merged:
            merged.append((text, link, bold, italic))
            continue
        prev_text, prev_link, prev_bold, prev_italic = merged[-1]
        if link and link == prev_link:
            merged[-1] = (
                prev_text + text,
                prev_link,
                prev_bold and bold,
                prev_italic and italic,
            )
        elif (
            link is None
            and prev_link is None
            and bold == prev_bold
            and italic == prev_italic
        ):
            merged[-1] = (prev_text + text, None, bold, italic)
        else:
            merged.append((text, link, bold, italic))

    parts: list[str] = []
    trailing_nl = False
    for text, link, bold, italic in merged:
        trailing_nl = text.endswith("\n")
        core = text[:-1] if trailing_nl else text
        if not core and trailing_nl:
            continue

        if link:
            lead_len = len(core) - len(core.lstrip(" \t"))
            trail_len = len(core) - len(core.rstrip(" \t"))
            lead = core[:lead_len]
            trail = core[len(core) - trail_len :] if trail_len else ""
            mid = core[lead_len : len(core) - trail_len if trail_len else None]
            # Plain link anchors (payload convention); outer bold handled below if all_bold
            formatted = f"{lead}[{mid}]({link}){trail}"
        elif all_bold:
            # Defer paragraph-level bold wrap
            formatted = core
        else:
            formatted = _format_span(core, bold=bold, italic=italic)

        parts.append(formatted)

    body = "".join(parts)
    if all_bold or all_italic:
        body = _format_span(body, bold=all_bold, italic=all_italic)
    if trailing_nl:
        body += "\n"
    return body.replace("****", "")


def _cell_text(cell: dict) -> str:
    bits: list[str] = []
    for el in cell.get("content") or []:
        p = el.get("paragraph")
        if not p:
            continue
        bits.append(_paragraph_text(p).rstrip("\n"))
    return " ".join(b for b in bits if b).replace("|", "\\|")


def _table_markdown(table: dict) -> str:
    rows: list[list[str]] = []
    for row in table.get("tableRows") or []:
        cells = [_cell_text(c) for c in row.get("tableCells") or []]
        rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    normalized = [r + [""] * (width - len(r)) for r in rows]
    header = normalized[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _list_prefix(
    paragraph: dict,
    lists: dict,
    counters: dict[tuple[str, int], int],
) -> str:
    bullet = paragraph.get("bullet")
    if not bullet:
        return ""
    list_id = bullet.get("listId")
    nesting = bullet.get("nestingLevel", 0) or 0
    list_def = (lists or {}).get(list_id) or {}
    levels = (list_def.get("listProperties") or {}).get("nestingLevels") or []
    level = levels[nesting] if nesting < len(levels) else {}
    glyph = level.get("glyphType") or ""
    indent = "  " * nesting
    ordered_glyphs = {
        "DECIMAL",
        "ZERO_DECIMAL",
        "UPPER_ALPHA",
        "LOWER_ALPHA",
        "UPPER_ROMAN",
        "LOWER_ROMAN",
    }
    # Many cost-guide lists use UNSPECIFIED but still render as 1. 2. 3. (startNumber set)
    is_ordered = glyph in ordered_glyphs or level.get("startNumber") is not None
    if is_ordered:
        key = (list_id, nesting)
        if key not in counters:
            counters[key] = int(level.get("startNumber") or 1)
        else:
            counters[key] += 1
        return f"{indent}{counters[key]}. "
    return f"{indent}* "


def document_tab_to_markdown(document_tab: dict) -> str:
    body = document_tab.get("body") or {}
    lists = document_tab.get("lists") or {}
    counters: dict[tuple[str, int], int] = {}
    lines: list[str] = []

    for el in body.get("content") or []:
        if "paragraph" in el:
            p = el["paragraph"]
            style = (p.get("paragraphStyle") or {}).get("namedStyleType") or "NORMAL_TEXT"
            text = _paragraph_text(p)
            text = text[:-1] if text.endswith("\n") else text
            prefix = _list_prefix(p, lists, counters)
            if style == "HEADING_1":
                lines.append(f"# {text}")
            elif style == "HEADING_2":
                lines.append(f"## {text}")
            elif style == "HEADING_3":
                lines.append(f"### {text}")
            elif style == "HEADING_4":
                lines.append(f"#### {text}")
            else:
                lines.append(f"{prefix}{text}" if prefix else text)
            lines.append("")
        elif "table" in el:
            lines.append(_table_markdown(el["table"]))
            lines.append("")

    out: list[str] = []
    blank = 0
    for line in lines:
        if line == "":
            blank += 1
            if blank <= 1:
                out.append("")
        else:
            blank = 0
            out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def fetch_docs_tab_markdown(url: str) -> str:
    doc_id, tab_id = parse_docs_url(url)
    service = docs_service()
    document = (
        service.documents()
        .get(documentId=doc_id, includeTabsContent=True)
        .execute()
    )
    tab = _find_tab(document, tab_id)
    document_tab = tab.get("documentTab")
    if not document_tab:
        raise LookupError(f"Tab {tab_id!r} has no document content")
    return document_tab_to_markdown(document_tab)
