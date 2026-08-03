"""Convert Docs price variables ($slug.modifier) into payload costField widgets."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Literal

from context_resolve import ContextRemap, ContextResolveError, resolve_by_context
from references import convert_references

ResolveMode = Literal["strict", "context"]

# Docs forms: $roach\_pest\_control.min  |  $roach_pest_control.min  |  $pest-control-cost.min
PRICE_VAR_RE = re.compile(
    r"\$("
    r"[A-Za-z0-9]+(?:(?:\\_|_|-)[A-Za-z0-9]+)*"
    r")\.(min|max|average)"
)

COSTFIELD_RE = re.compile(
    r'\{costField type="([^"]+)" variable="([^"]+)" value="(min|max|average)"\}'
)


@dataclass(frozen=True)
class PriceVarMatch:
    raw: str  # full match including $ and modifier
    slug_raw: str
    slug: str  # normalized kebab-case
    modifier: str  # min | max | average
    start: int
    end: int


@dataclass(frozen=True)
class CostFieldWidget:
    type: str
    variable: str
    value: str

    def render(self) -> str:
        return (
            f'{{costField type="{self.type}" '
            f'variable="{self.variable}" value="{self.value}"}}'
        )


@dataclass(frozen=True)
class ConversionError:
    slug: str
    modifier: str
    raw: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_slug(slug_raw: str) -> str:
    """Turn Docs slug into payload kebab slug: escaped/plain underscores → '-'."""
    return slug_raw.replace("\\_", "-").replace("_", "-")


def find_price_vars(text: str) -> list[PriceVarMatch]:
    matches: list[PriceVarMatch] = []
    for m in PRICE_VAR_RE.finditer(text):
        slug_raw = m.group(1)
        matches.append(
            PriceVarMatch(
                raw=m.group(0),
                slug_raw=slug_raw,
                slug=normalize_slug(slug_raw),
                modifier=m.group(2),
                start=m.start(),
                end=m.end(),
            )
        )
    return matches


def index_cost_fields(payload: str) -> dict[str, str]:
    """Map variable slug → costField type (from first occurrence in payload)."""
    index: dict[str, str] = {}
    for m in COSTFIELD_RE.finditer(payload):
        field_type, variable, _value = m.group(1), m.group(2), m.group(3)
        index.setdefault(variable, field_type)
    return index


def resolve_widget(
    slug: str,
    modifier: str,
    cost_field_types: dict[str, str],
) -> CostFieldWidget | None:
    field_type = cost_field_types.get(slug)
    if field_type is None:
        return None
    return CostFieldWidget(type=field_type, variable=slug, value=modifier)


def convert_price_vars(
    text: str,
    cost_field_types: dict[str, str],
    *,
    mode: ResolveMode = "strict",
    payload: str | None = None,
    remap_cache: dict[str, tuple[str, str]] | None = None,
    context_text: str | None = None,
) -> tuple[str, list[ConversionError], list[ContextRemap]]:
    """Replace Docs price vars with costField widgets; collect unresolved slugs."""
    matches = find_price_vars(text)
    if not matches:
        return text, [], []

    errors: list[ConversionError] = []
    remaps: list[ContextRemap] = []
    parts: list[str] = []
    cursor = 0
    cache = remap_cache if remap_cache is not None else {}
    search_text = context_text if context_text is not None else text

    for match in matches:
        parts.append(text[cursor : match.start])
        widget = resolve_widget(match.slug, match.modifier, cost_field_types)

        if widget is None and match.slug in cache:
            field_type, variable = cache[match.slug]
            widget = CostFieldWidget(
                type=field_type, variable=variable, value=match.modifier
            )

        if widget is None and mode == "context":
            if not payload:
                errors.append(
                    ConversionError(
                        slug=match.slug,
                        modifier=match.modifier,
                        raw=match.raw,
                        message=(
                            f'variable="{match.slug}" not found; '
                            "context mode requires payload text"
                        ),
                    )
                )
                parts.append(match.raw)
                cursor = match.end
                continue

            resolved, remap, ctx_err = resolve_by_context(
                match.slug, search_text, payload
            )
            if resolved is not None and remap is not None:
                field_type, variable = resolved
                cache[match.slug] = (field_type, variable)
                cost_field_types.setdefault(variable, field_type)
                widget = CostFieldWidget(
                    type=field_type, variable=variable, value=match.modifier
                )
                remaps.append(remap)
            else:
                message = (
                    ctx_err.message
                    if ctx_err
                    else f'variable="{match.slug}" not found in payload'
                )
                errors.append(
                    ConversionError(
                        slug=match.slug,
                        modifier=match.modifier,
                        raw=match.raw,
                        message=message,
                    )
                )
                parts.append(match.raw)
                cursor = match.end
                continue

        if widget is None:
            errors.append(
                ConversionError(
                    slug=match.slug,
                    modifier=match.modifier,
                    raw=match.raw,
                    message=(
                        f'variable="{match.slug}" not found in payload; '
                        "needs manual mapping"
                    ),
                )
            )
            parts.append(match.raw)
        else:
            parts.append(widget.render())
        cursor = match.end

    parts.append(text[cursor:])
    return "".join(parts), errors, remaps


def convert_lines(
    lines: list[str],
    cost_field_types: dict[str, str],
    *,
    mode: ResolveMode = "strict",
    payload: str | None = None,
    remap_cache: dict[str, tuple[str, str]] | None = None,
    context_text: str | None = None,
) -> tuple[list[str], list[ConversionError], list[ContextRemap]]:
    out: list[str] = []
    errors: list[ConversionError] = []
    remaps: list[ContextRemap] = []
    seen_err: set[tuple[str, str]] = set()
    seen_remap: set[str] = set()
    cache = remap_cache if remap_cache is not None else {}

    for line in lines:
        converted = convert_references(line)
        converted, line_errors, line_remaps = convert_price_vars(
            converted,
            cost_field_types,
            mode=mode,
            payload=payload,
            remap_cache=cache,
            context_text=context_text,
        )
        out.append(converted)
        for err in line_errors:
            key = (err.slug, err.modifier)
            if key not in seen_err:
                seen_err.add(key)
                errors.append(err)
        for remap in line_remaps:
            if remap.docs_slug not in seen_remap:
                seen_remap.add(remap.docs_slug)
                remaps.append(remap)

    return out, errors, remaps
