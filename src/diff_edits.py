"""Diff editorial Cost Guide Docs (original vs updated)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher, unified_diff
from pathlib import Path


@dataclass(frozen=True)
class EditHunk:
    """A contiguous editorial change between original and updated docs."""

    op: str  # replace | delete | insert
    # 1-based inclusive ranges on the side with content.
    # insert: original_* = anchor line after which text was added (0 = BOF).
    # delete: updated_* = anchor line after which text was removed.
    original_start: int
    original_end: int
    updated_start: int
    updated_end: int
    original_lines: list[str]
    updated_lines: list[str]
    # Equal lines immediately before/after this hunk (for insert anchors).
    before_context: list[str] = field(default_factory=list)
    after_context: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def diff_files(original: Path, updated: Path) -> tuple[str, list[EditHunk]]:
    return diff_texts(
        original.read_text(encoding="utf-8"),
        updated.read_text(encoding="utf-8"),
        fromfile=str(original),
        tofile=str(updated),
    )


def diff_texts(
    original_text: str,
    updated_text: str,
    *,
    fromfile: str = "original",
    tofile: str = "updated",
) -> tuple[str, list[EditHunk]]:
    original_lines = _text_to_lines(original_text)
    updated_lines = _text_to_lines(updated_text)
    text = unified_diff_text(
        original_lines,
        updated_lines,
        fromfile=fromfile,
        tofile=tofile,
    )
    hunks = edit_hunks(original_lines, updated_lines)
    return text, hunks


def _text_to_lines(text: str) -> list[str]:
    if text and not text.endswith("\n"):
        text += "\n"
    return text.splitlines(keepends=True)


def read_lines(path: Path) -> list[str]:
    return _text_to_lines(path.read_text(encoding="utf-8"))


def unified_diff_text(
    original_lines: list[str],
    updated_lines: list[str],
    *,
    fromfile: str = "original",
    tofile: str = "updated",
    context: int = 3,
) -> str:
    diff = unified_diff(
        original_lines,
        updated_lines,
        fromfile=fromfile,
        tofile=tofile,
        n=context,
    )
    return "".join(diff)


def _strip_lines(lines: list[str]) -> list[str]:
    return [line.rstrip("\n") for line in lines]


def edit_hunks(
    original_lines: list[str],
    updated_lines: list[str],
) -> list[EditHunk]:
    """Return only changed blocks (no equal spans)."""
    matcher = SequenceMatcher(a=original_lines, b=updated_lines, autojunk=False)
    opcodes = matcher.get_opcodes()
    hunks: list[EditHunk] = []

    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if tag == "equal":
            continue
        if tag == "replace":
            op = "replace"
        elif tag == "delete":
            op = "delete"
        elif tag == "insert":
            op = "insert"
        else:
            continue

        if op == "insert":
            original_start = i1
            original_end = i1
            updated_start = j1 + 1
            updated_end = j2
        elif op == "delete":
            original_start = i1 + 1
            original_end = i2
            updated_start = j1
            updated_end = j1
        else:
            original_start = i1 + 1
            original_end = i2
            updated_start = j1 + 1
            updated_end = j2

        before: list[str] = []
        after: list[str] = []
        if idx > 0 and opcodes[idx - 1][0] == "equal":
            _t, pi1, pi2, pj1, pj2 = opcodes[idx - 1]
            before = _strip_lines(updated_lines[pj1:pj2][-3:])
        if idx + 1 < len(opcodes) and opcodes[idx + 1][0] == "equal":
            _t, ni1, ni2, nj1, nj2 = opcodes[idx + 1]
            after = _strip_lines(updated_lines[nj1:nj2][:3])

        hunks.append(
            EditHunk(
                op=op,
                original_start=original_start,
                original_end=original_end,
                updated_start=updated_start,
                updated_end=updated_end,
                original_lines=_strip_lines(original_lines[i1:i2]),
                updated_lines=_strip_lines(updated_lines[j1:j2]),
                before_context=before,
                after_context=after,
            )
        )

    return hunks
