"""Post-process edit hunks: convert Docs price vars using the published payload."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from context_resolve import ContextRemap
from diff_edits import EditHunk, diff_files, diff_texts
from price_vars import ConversionError, ResolveMode, convert_lines, index_cost_fields


@dataclass(frozen=True)
class ProcessedHunk:
    op: str
    original_start: int
    original_end: int
    updated_start: int
    updated_end: int
    original_lines: list[str]
    updated_lines: list[str]
    # After price-var → costField conversion (same lines if no vars / unresolved)
    original_lines_payload: list[str]
    updated_lines_payload: list[str]
    conversion_errors: list[ConversionError]
    context_remaps: list[ContextRemap]
    before_context: list[str]
    after_context: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def process_hunk(
    hunk: EditHunk,
    cost_field_types: dict[str, str],
    *,
    mode: ResolveMode = "strict",
    payload: str | None = None,
) -> ProcessedHunk:
    # Prefer original prose for context search — payload still mirrors the pre-edit text.
    context_text = "\n".join(hunk.original_lines).strip() or "\n".join(
        hunk.updated_lines
    )
    shared_cache: dict[str, tuple[str, str]] = {}

    original_payload, original_errors, original_remaps = convert_lines(
        hunk.original_lines,
        cost_field_types,
        mode=mode,
        payload=payload,
        remap_cache=shared_cache,
        context_text=context_text or None,
    )
    updated_payload, updated_errors, updated_remaps = convert_lines(
        hunk.updated_lines,
        cost_field_types,
        mode=mode,
        payload=payload,
        remap_cache=shared_cache,
        context_text=context_text or None,
    )

    seen_err: set[tuple[str, str]] = set()
    errors: list[ConversionError] = []
    for err in original_errors + updated_errors:
        key = (err.slug, err.modifier)
        if key not in seen_err:
            seen_err.add(key)
            errors.append(err)

    seen_remap: set[str] = set()
    remaps: list[ContextRemap] = []
    for remap in original_remaps + updated_remaps:
        if remap.docs_slug not in seen_remap:
            seen_remap.add(remap.docs_slug)
            remaps.append(remap)

    return ProcessedHunk(
        op=hunk.op,
        original_start=hunk.original_start,
        original_end=hunk.original_end,
        updated_start=hunk.updated_start,
        updated_end=hunk.updated_end,
        original_lines=list(hunk.original_lines),
        updated_lines=list(hunk.updated_lines),
        original_lines_payload=original_payload,
        updated_lines_payload=updated_payload,
        conversion_errors=errors,
        context_remaps=remaps,
        before_context=list(hunk.before_context),
        after_context=list(hunk.after_context),
    )


def process_guide(
    original: Path,
    updated: Path,
    payload: Path,
    *,
    mode: ResolveMode = "strict",
) -> tuple[str, list[ProcessedHunk], list[ConversionError], list[ContextRemap]]:
    unified, hunks = diff_files(original, updated)
    payload_text = payload.read_text(encoding="utf-8")
    return _process(unified, hunks, payload_text, mode=mode)


def process_guide_texts(
    original_text: str,
    updated_text: str,
    payload_text: str,
    *,
    fromfile: str = "original",
    tofile: str = "updated",
    mode: ResolveMode = "strict",
) -> tuple[str, list[ProcessedHunk], list[ConversionError], list[ContextRemap]]:
    unified, hunks = diff_texts(
        original_text,
        updated_text,
        fromfile=fromfile,
        tofile=tofile,
    )
    return _process(unified, hunks, payload_text, mode=mode)


def _process(
    unified: str,
    hunks: list[EditHunk],
    payload_text: str,
    *,
    mode: ResolveMode = "strict",
) -> tuple[str, list[ProcessedHunk], list[ConversionError], list[ContextRemap]]:
    cost_field_types = index_cost_fields(payload_text)
    processed = [
        process_hunk(h, cost_field_types, mode=mode, payload=payload_text)
        for h in hunks
    ]
    all_errors: list[ConversionError] = []
    seen_slugs: set[str] = set()
    all_remaps: list[ContextRemap] = []
    seen_remaps: set[str] = set()
    for h in processed:
        for err in h.conversion_errors:
            if err.slug not in seen_slugs:
                seen_slugs.add(err.slug)
                all_errors.append(err)
        for remap in h.context_remaps:
            if remap.docs_slug not in seen_remaps:
                seen_remaps.add(remap.docs_slug)
                all_remaps.append(remap)
    return unified, processed, all_errors, all_remaps
