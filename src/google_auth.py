"""Load Google service-account credentials from .env."""

from __future__ import annotations

import json
import os
from functools import lru_cache

from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/documents.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

PAYLOAD_SPREADSHEET_ID = "1EO6xwS7VfT1fuUF7SfxdfCGDCz9MF-NxjApx7kCJzBg"
PAYLOAD_SHEET_TITLE = "Cost Guide Content"


def load_env(dotenv_path: str | None = None) -> None:
    load_dotenv(dotenv_path)


@lru_cache(maxsize=1)
def service_account_info() -> dict:
    raw = os.environ.get("GOOGLE_SHEETS_CREDENTIALS_JSON")
    if not raw:
        raise RuntimeError("GOOGLE_SHEETS_CREDENTIALS_JSON is not set")
    return json.loads(raw)


def credentials():
    return service_account.Credentials.from_service_account_info(
        service_account_info(),
        scopes=SCOPES,
    )


def sheets_service():
    return build("sheets", "v4", credentials=credentials(), cache_discovery=False)


def docs_service():
    return build("docs", "v1", credentials=credentials(), cache_discovery=False)
