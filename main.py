#!/usr/bin/env python3
"""CLI: diff Cost Guide Docs edits and patch the published payload."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from apply_hunks import apply_hunks_to_payload  # noqa: E402
from docs_markdown import fetch_docs_tab_markdown  # noqa: E402
from google_auth import load_env  # noqa: E402
from process_hunks import process_guide_texts  # noqa: E402
from sheets_payload import fetch_payload_by_slug  # noqa: E402


def main() -> int:
    load_env(str(ROOT / ".env"))

    parser = argparse.ArgumentParser(
        description=(
            "Diff original vs updated Cost Guide Docs (URLs or local .md), "
            "convert inline widgets, and write an updated payload."
        ),
    )
    parser.add_argument(
        "--original",
        default=(
            "https://docs.google.com/document/d/"
            "197gZivqgyFrY5oeZ0SdyUEFyI7J4zglSRYKxgg0p6lo/edit?tab=t.0"
        ),
        help="Original Docs URL (with ?tab=) or local .md path",
    )
    parser.add_argument(
        "--updated",
        default=(
            "https://docs.google.com/document/d/"
            "197gZivqgyFrY5oeZ0SdyUEFyI7J4zglSRYKxgg0p6lo/edit?tab=t.2dbwjda8nigy"
        ),
        help="Updated Docs URL (with ?tab=) or local .md path",
    )
    parser.add_argument(
        "--slug",
        default="painting",
        help="Cost guide slug (column H in the content sheet)",
    )
    parser.add_argument(
        "--payload",
        type=Path,
        default=None,
        help="Optional local payload file (skips Sheets lookup)",
    )
    parser.add_argument(
        "--resolve",
        choices=("strict", "context"),
        default="strict",
        help=(
            "Price-var resolve mode: 'strict' errors on missing slug; "
            "'context' remaps via plain-text paragraph match in payload"
        ),
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=ROOT / "outputs",
        help="Directory for outputs (default: outputs/)",
    )
    args = parser.parse_args()
    stem = args.slug.strip()

    # --- load inputs ---
    if args.original.startswith("http"):
        print("fetching original docs…", file=sys.stderr)
        original_text = fetch_docs_tab_markdown(args.original)
    else:
        original_text = Path(args.original).read_text(encoding="utf-8")

    if args.updated.startswith("http"):
        print("fetching updated docs…", file=sys.stderr)
        updated_text = fetch_docs_tab_markdown(args.updated)
    else:
        updated_text = Path(args.updated).read_text(encoding="utf-8")

    if args.payload is not None:
        payload_text = args.payload.read_text(encoding="utf-8")
    else:
        print(f"fetching payload for slug={stem!r}…", file=sys.stderr)
        payload_text = fetch_payload_by_slug(stem)

    print(f"resolve mode: {args.resolve}", file=sys.stderr)

    # --- process ---
    unified, hunks, errors, remaps = process_guide_texts(
        original_text,
        updated_text,
        payload_text,
        fromfile="original",
        tofile="updated",
        mode=args.resolve,
    )
    apply_result = apply_hunks_to_payload(payload_text, hunks)

    print(unified or "(no differences)\n")
    print(f"# {len(hunks)} edit hunk(s)", file=sys.stderr)
    if remaps:
        print(f"# {len(remaps)} context remap(s):", file=sys.stderr)
        for remap in remaps:
            print(f"  - {remap.message}", file=sys.stderr)
    if errors:
        print(f"# {len(errors)} price-var conversion error(s):", file=sys.stderr)
        for err in errors:
            print(f"  - {err.message} (raw={err.raw!r})", file=sys.stderr)
    print(
        f"# apply: {len(apply_result.applied)} applied, "
        f"{len(apply_result.skipped)} skipped",
        file=sys.stderr,
    )

    # --- write outputs ---
    args.output_dir.mkdir(parents=True, exist_ok=True)
    suffix = f".{args.resolve}" if args.resolve != "strict" else ""
    # Keep stable names; also write mode-tagged copies when using context
    base = stem

    (args.output_dir / f"{base}.original.md").write_text(original_text, encoding="utf-8")
    (args.output_dir / f"{base}.updated.md").write_text(updated_text, encoding="utf-8")
    (args.output_dir / f"{base}.diff").write_text(unified, encoding="utf-8")
    (args.output_dir / f"{base}.hunks{suffix}.json").write_text(
        json.dumps([h.to_dict() for h in hunks], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / f"{base}.errors{suffix}.json").write_text(
        json.dumps([e.to_dict() for e in errors], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / f"{base}.remaps{suffix}.json").write_text(
        json.dumps([r.to_dict() for r in remaps], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / f"{base}.apply{suffix}.json").write_text(
        json.dumps(
            {"applied": apply_result.applied, "skipped": apply_result.skipped},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (args.output_dir / f"{base}.payload.updated{suffix}.txt").write_text(
        apply_result.payload,
        encoding="utf-8",
    )
    (args.output_dir / f"{base}.payload.original.txt").write_text(
        payload_text,
        encoding="utf-8",
    )

    for name in (
        f"{base}.hunks{suffix}.json",
        f"{base}.errors{suffix}.json",
        f"{base}.remaps{suffix}.json",
        f"{base}.apply{suffix}.json",
        f"{base}.payload.updated{suffix}.txt",
    ):
        print(f"wrote {args.output_dir / name}", file=sys.stderr)

    return 1 if errors or apply_result.skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())
