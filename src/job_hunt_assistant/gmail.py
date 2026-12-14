"""Read job alert emails from Gmail.

Read-only access (gmail.readonly). You sign in once in your browser with
Google's own page; the app never sees your password. The sign-in token is kept
in data/gmail_token.json on your computer (git-ignored), and you can revoke it
any time at https://myaccount.google.com/permissions.

Only messages from job alert senders are requested, and only the jobs found in
them are stored; email bodies are never saved.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterator

from .alerts import GMAIL_QUERY, html_to_text_with_links
from .errors import ConfigError, JobHuntError

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


@dataclass
class AlertEmail:
    id: str
    sender: str
    subject: str
    received_at: str | None
    text: str


def _decode(data: str | None) -> str:
    if not data:
        return ""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def body_text(payload: dict) -> str:
    """Prefer the plain-text part; fall back to HTML converted with its links kept."""
    plain, html = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        if part.get("parts"):
            for p in part["parts"]:
                walk(p)
        elif mime == "text/plain":
            plain.append(_decode(part.get("body", {}).get("data")))
        elif mime == "text/html":
            html.append(_decode(part.get("body", {}).get("data")))

    walk(payload)
    text = "\n".join(plain).strip()
    # Some senders' plain parts omit the links; use the HTML then.
    if html and (not text or ("http" not in text)):
        return html_to_text_with_links("\n".join(html))
    return text


def header(payload: dict, name: str) -> str:
    for h in payload.get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


class GmailReader:
    def __init__(self, credentials_path: Path, token_path: Path, service: Any = None):
        self.credentials_path = Path(credentials_path)
        self.token_path = Path(token_path)
        self._service = service

    # -- connection
    @property
    def has_credentials_file(self) -> bool:
        return self.credentials_path.exists()

    @property
    def connected(self) -> bool:
        return self._service is not None or self.token_path.exists()

    def _load_creds(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not self.token_path.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                self.token_path.write_text(creds.to_json(), encoding="utf-8")
            except Exception as exc:
                log.warning("Gmail token refresh failed: %s", exc)
                return None
        return creds if creds and creds.valid else None

    def connect(self) -> None:
        """Open Google's sign-in page in the browser and save the token."""
        if not self.has_credentials_file:
            raise ConfigError(
                f"Gmail isn't set up yet: save your Google OAuth client file as '{self.credentials_path}'. "
                "The README's 'Connect Gmail' section walks through it in about 5 minutes."
            )
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_path), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                                      success_message="Gmail is connected. You can close this tab and go back to Job Hunt.")
        if not creds:
            raise JobHuntError("Google sign-in didn't finish. Try connecting again.")
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json(), encoding="utf-8")
        self._service = None

    def disconnect(self) -> None:
        self.token_path.unlink(missing_ok=True)
        self._service = None

    def service(self):
        if self._service is not None:
            return self._service
        creds = self._load_creds()
        if not creds:
            raise ConfigError("Gmail isn't connected, or the sign-in expired. Click 'Connect Gmail' to sign in again.")
        from googleapiclient.discovery import build

        self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    # -- reading
    def alert_emails(self, days: int = 7, skip_ids: set[str] = frozenset(),
                     max_messages: int = 200) -> Iterator[AlertEmail]:
        return self.messages(GMAIL_QUERY, days, skip_ids, max_messages)

    def application_emails(self, days: int = 30, skip_ids: set[str] = frozenset(),
                           max_messages: int = 300) -> Iterator[AlertEmail]:
        from .tracking import TRACKING_QUERY

        return self.messages(TRACKING_QUERY, days, skip_ids, max_messages)

    def messages(self, base_query: str, days: int, skip_ids: set[str] = frozenset(),
                 max_messages: int = 200) -> Iterator[AlertEmail]:
        svc = self.service()
        query = f"{base_query} newer_than:{max(1, int(days))}d"
        page_token, fetched = None, 0
        while fetched < max_messages:
            resp = svc.users().messages().list(userId="me", q=query, maxResults=100,
                                               pageToken=page_token).execute()
            for ref in resp.get("messages", []):
                if ref["id"] in skip_ids:
                    continue
                msg = svc.users().messages().get(userId="me", id=ref["id"], format="full").execute()
                payload = msg.get("payload", {})
                date = header(payload, "Date")
                try:
                    received = parsedate_to_datetime(date).isoformat() if date else None
                except (TypeError, ValueError):
                    received = None
                fetched += 1
                yield AlertEmail(ref["id"], header(payload, "From"), header(payload, "Subject"),
                                 received, body_text(payload))
                if fetched >= max_messages:
                    return
            page_token = resp.get("nextPageToken")
            if not page_token:
                return
