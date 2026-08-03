"""Apply converted edit hunks onto the published payload text."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from process_hunks import ProcessedHunk

LIST_PREFIX_RE = re.compile(r"^(\s*)(?:\d+\.\s+|\*\s+|-\s+)")
BOLD_COLON_RE = re.compile(r"\*\*([^*]+?):\s*\*\*")
LINK_BOLD_RE = re.compile(r"\[\*\*([^*]+)\*\*\]\(([^)]+)\)")
BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WIDGET_RE = re.compile(r"\{[^}]+\}")
WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ApplyResult:
    payload: str
    applied: list[dict]
    skipped: list[dict]

    def to_dict(self) -> dict:
        return asdict(self)


def _block(lines: list[str]) -> str:
    return "\n".join(lines)


def normalize_for_match(text: str) -> str:
    """Normalize formatting so Docs markdown can match payload prose."""
    text = BOLD_COLON_RE.sub(r"**\1:**", text)
    text = LINK_BOLD_RE.sub(r"[\1](\2)", text)
    text = LIST_PREFIX_RE.sub(" ", text)
    text = BOLD_RE.sub(r"\1", text)
    text = ITALIC_RE.sub(r"\1", text)
    text = LINK_RE.sub(r"\1", text)
    text = WIDGET_RE.sub(" ", text)
    text = text.replace("****", "")
    text = WHITESPACE_RE.sub(" ", text).strip().lower()
    return text


def _plain_fingerprint(text: str) -> str:
    return normalize_for_match(text)


def find_exact(payload: str, block: str) -> int | None:
    if not block:
        return None
    idx = payload.find(block)
    return idx if idx >= 0 else None


def find_normalized_span(payload: str, block: str) -> tuple[int, int] | None:
    """
    Find a payload span whose normalized form equals the block's.
    Prefers single-paragraph matches; also tries multi-line windows.
    """
    target = _plain_fingerprint(block)
    if len(target) < 20:
        return None

    lines = payload.split("\n")
    # Map line start offsets
    offsets: list[int] = []
    pos = 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1  # + newline

    block_line_count = max(1, block.count("\n") + 1)

    # Exact paragraph / window size first, then nearby sizes
    for window in range(block_line_count, block_line_count + 3):
        hits: list[tuple[int, int]] = []
        for i in range(0, len(lines) - window + 1):
            chunk = "\n".join(lines[i : i + window])
            if _plain_fingerprint(chunk) == target:
                start = offsets[i]
                end = offsets[i + window - 1] + len(lines[i + window - 1])
                hits.append((start, end))
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return None  # ambiguous

    # Containment fallback: unique payload paragraph containing a long needle
    needles = [
        n
        for n in (
            target,
            target[:120] if len(target) > 120 else "",
            " ".join(target.split()[:12]),
            " ".join(target.split()[-12:]),
        )
        if len(n) >= 24
    ]
    for needle in needles:
        hits = []
        for i, line in enumerate(lines):
            plain = _plain_fingerprint(line)
            if needle in plain or plain in needle:
                if len(plain) < 20:
                    continue
                # Require substantial overlap
                if plain == target or needle in plain:
                    start = offsets[i]
                    end = start + len(line)
                    hits.append((start, end))
        # dedupe
        uniq = list(dict.fromkeys(hits))
        if len(uniq) == 1:
            return uniq[0]
    return None


def replace_span(payload: str, start: int, end: int, new: str) -> str:
    return payload[:start] + new + payload[end:]


def _find_anchor_index(payload: str, context_lines: list[str]) -> int | None:
    """Return index where context block starts in payload (first non-empty line match)."""
    for line in context_lines:
        if not line.strip():
            continue
        # Prefer exact, then normalized unique paragraph
        idx = find_exact(payload, line)
        if idx is not None:
            return idx
        span = find_normalized_span(payload, line)
        if span is not None:
            return span[0]
    return None


def _similar_plain(a: str, b: str, threshold: float = 0.72) -> bool:
    fa, fb = _plain_fingerprint(a), _plain_fingerprint(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    # token Jaccard
    ta, tb = set(fa.split()), set(fb.split())
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= threshold


def apply_hunks_to_payload(
    payload: str,
    hunks: list[ProcessedHunk],
) -> ApplyResult:
    """
    For each hunk without conversion errors, replace/delete/insert converted
    blocks inside the payload text (exact match, then normalized match).
    """
    text = payload
    applied: list[dict] = []
    skipped: list[dict] = []
    consumed_deletes: set[int] = set()

    # Pair inserts with later deletes of similar content (section moves)
    insert_to_delete: dict[int, int] = {}
    for i, hunk in enumerate(hunks):
        if hunk.op != "insert" or hunk.conversion_errors:
            continue
        insert_block = _block(hunk.updated_lines_payload)
        for j, other in enumerate(hunks):
            if j <= i or other.op != "delete" or other.conversion_errors:
                continue
            delete_block = _block(other.original_lines_payload)
            if _similar_plain(insert_block, delete_block):
                insert_to_delete[i] = j
                break

    for idx, hunk in enumerate(hunks):
        meta = {
            "hunk_index": idx,
            "op": hunk.op,
            "updated_start": hunk.updated_start,
            "updated_end": hunk.updated_end,
        }
        if idx in consumed_deletes:
            applied.append({**meta, "action": "delete_consumed_by_move"})
            continue

        if hunk.conversion_errors:
            # Table-row edits against {table} tokens — clearer reason
            joined = "\n".join(hunk.original_lines + hunk.updated_lines)
            reason = "conversion_errors"
            if joined.lstrip().startswith("|"):
                reason = "table_row_not_in_payload"
            skipped.append(
                {
                    **meta,
                    "reason": reason,
                    "errors": [e.to_dict() for e in hunk.conversion_errors],
                }
            )
            continue

        if hunk.op == "insert" and idx in insert_to_delete:
            del_idx = insert_to_delete[idx]
            del_hunk = hunks[del_idx]
            old = _block(del_hunk.original_lines_payload)
            new = _block(hunk.updated_lines_payload)

            span = None
            exact = find_exact(text, old)
            if exact is not None:
                span = (exact, exact + len(old))
            else:
                span = find_normalized_span(text, old)

            if span is None:
                skipped.append({**meta, "reason": "move_source_not_found_in_payload"})
                continue

            # Cut from old location — relocate payload block (keeps costFields / formatting)
            block = text[span[0] : span[1]]
            text_without = text[: span[0]] + text[span[1] :]
            moving = block.strip("\n")

            anchor = _find_anchor_index(text_without, hunk.after_context)
            if anchor is None:
                # Fallback: keep cut only if we can't place — skip whole move
                skipped.append({**meta, "reason": "move_anchor_not_found"})
                continue

            # Ensure surrounding newlines
            prefix = "" if anchor == 0 or text_without[anchor - 1] == "\n" else "\n"
            insert_text = prefix + moving
            if not insert_text.endswith("\n"):
                insert_text += "\n"
            if anchor < len(text_without) and text_without[anchor] != "\n":
                insert_text += "\n"

            text = text_without[:anchor] + insert_text + text_without[anchor:]
            consumed_deletes.add(del_idx)
            applied.append(
                {
                    **meta,
                    "action": "move",
                    "paired_delete_hunk": del_idx,
                }
            )
            continue

        if hunk.op == "delete":
            old = _block(hunk.original_lines_payload)
            if not old.strip("\n"):
                skipped.append({**meta, "reason": "empty_original_block"})
                continue
            exact = find_exact(text, old)
            if exact is not None:
                text = text[:exact] + text[exact + len(old) :]
                applied.append({**meta, "action": "delete"})
                continue
            span = find_normalized_span(text, old)
            if span is None:
                skipped.append({**meta, "reason": "original_block_not_found_in_payload"})
                continue
            text = replace_span(text, span[0], span[1], "")
            applied.append({**meta, "action": "delete_normalized"})
            continue

        if hunk.op == "insert":
            new = _block(hunk.updated_lines_payload)
            if not new.strip("\n"):
                skipped.append({**meta, "reason": "empty_insert_block"})
                continue
            anchor = _find_anchor_index(text, hunk.after_context)
            if anchor is None:
                skipped.append({**meta, "reason": "insert_anchor_not_found"})
                continue
            insert_text = new
            if not insert_text.endswith("\n"):
                insert_text += "\n"
            if anchor > 0 and text[anchor - 1] != "\n":
                insert_text = "\n" + insert_text
            text = text[:anchor] + insert_text + text[anchor:]
            applied.append({**meta, "action": "insert"})
            continue

        # replace
        old = _block(hunk.original_lines_payload)
        new = _block(hunk.updated_lines_payload)
        if not old.strip("\n"):
            skipped.append({**meta, "reason": "empty_original_block"})
            continue
        if old == new:
            skipped.append({**meta, "reason": "no_effective_change_after_conversion"})
            continue

        exact = find_exact(text, old)
        if exact is not None:
            text = text[:exact] + new + text[exact + len(old) :]
            applied.append({**meta, "action": "replace"})
            continue

        span = find_normalized_span(text, old)
        if span is None:
            skipped.append({**meta, "reason": "original_block_not_found_in_payload"})
            continue

        # Preserve payload list marker when Docs/export marker differs (* vs 3.)
        payload_slice = text[span[0] : span[1]]
        old_prefix = LIST_PREFIX_RE.match(payload_slice)
        new_body = new
        if old_prefix:
            new_body = LIST_PREFIX_RE.sub(old_prefix.group(0), new, count=1)
            if not LIST_PREFIX_RE.match(new):
                new_body = old_prefix.group(0) + new.lstrip()

        text = replace_span(text, span[0], span[1], new_body)
        applied.append({**meta, "action": "replace_normalized"})

    return ApplyResult(payload=text, applied=applied, skipped=skipped)
