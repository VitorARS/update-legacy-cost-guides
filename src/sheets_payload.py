"""Fetch published Cost Guide payload from the content spreadsheet."""

from __future__ import annotations

from google_auth import (
    PAYLOAD_SHEET_TITLE,
    PAYLOAD_SPREADSHEET_ID,
    sheets_service,
)


def fetch_payload_by_slug(
    slug: str,
    *,
    spreadsheet_id: str = PAYLOAD_SPREADSHEET_ID,
    sheet_title: str = PAYLOAD_SHEET_TITLE,
) -> str:
    """Find row where column H == slug and return column F (content_markdown)."""
    service = sheets_service()
    result = (
        service.spreadsheets()
        .values()
        .get(
            spreadsheetId=spreadsheet_id,
            range=f"'{sheet_title}'!F:H",
        )
        .execute()
    )
    rows = result.get("values") or []
    if not rows:
        raise LookupError(f"No data in sheet {sheet_title!r}")

    start = 0
    if rows and len(rows[0]) >= 3 and str(rows[0][2]).strip().lower() == "slug":
        start = 1

    needle = slug.strip().lower()
    matches: list[str] = []
    for row in rows[start:]:
        if len(row) < 3:
            continue
        cell_f, cell_h = row[0], row[2]
        if str(cell_h).strip().lower() == needle:
            matches.append(str(cell_f))

    if not matches:
        raise LookupError(f"slug {slug!r} not found in column H of {sheet_title!r}")
    if len(matches) > 1:
        raise LookupError(f"slug {slug!r} matched {len(matches)} rows; expected 1")
    return matches[0]
