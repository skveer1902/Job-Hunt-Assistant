"""Settings and logging.

All settings come from environment variables (optionally loaded from a
``.env`` file). Secrets such as the API key are never hard-coded.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PLACEHOLDERS = {"", "your-key-here", "your-api-key"}


def _secret(*names: str) -> str | None:
    """First real value among these environment variables (placeholders don't count)."""
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value not in PLACEHOLDERS:
            return value
    return None

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    model: str
    db_path: Path
    cv_path: Path
    letters_dir: Path
    log_level: str
    adzuna_id: str | None = None
    adzuna_key: str | None = None
    adzuna_country: str = "us"
    gmail_credentials: Path = Path("data/gmail_credentials.json")
    gmail_token: Path = Path("data/gmail_token.json")
    gemini_api_key: str | None = None
    gemini_model: str = DEFAULT_GEMINI_MODEL
    ai_provider: str | None = None

    @classmethod
    def from_env(cls, env_file: str | os.PathLike | None = ".env") -> "Settings":
        if env_file and Path(env_file).exists():
            load_dotenv(env_file, override=False)
        return cls(
            api_key=_secret("ANTHROPIC_API_KEY"),
            model=os.getenv("JOBHUNT_MODEL", DEFAULT_MODEL),
            db_path=Path(os.getenv("JOBHUNT_DB_PATH", "data/jobhunt.db")),
            cv_path=Path(os.getenv("JOBHUNT_CV_PATH", "data/cv.md")),
            letters_dir=Path(os.getenv("JOBHUNT_LETTERS_DIR", "letters")),
            log_level=os.getenv("JOBHUNT_LOG_LEVEL", "INFO").upper(),
            adzuna_id=os.getenv("ADZUNA_APP_ID") or None,
            adzuna_key=os.getenv("ADZUNA_APP_KEY") or None,
            adzuna_country=os.getenv("ADZUNA_COUNTRY", "us").lower(),
            gmail_credentials=Path(os.getenv("JOBHUNT_GMAIL_CREDENTIALS", "data/gmail_credentials.json")),
            gmail_token=Path(os.getenv("JOBHUNT_GMAIL_TOKEN", "data/gmail_token.json")),
            gemini_api_key=_secret("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            gemini_model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
            ai_provider=(os.getenv("JOBHUNT_AI_PROVIDER") or "").lower() or None,
        )


def setup_logging(level: str = "INFO", log_file: str | None = None) -> None:
    """Log to stderr only.

    The MCP stdio transport uses stdout for protocol messages, so anything
    printed there would corrupt the connection.
    """
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if log_file:
        try:
            from logging.handlers import RotatingFileHandler

            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"))
        except OSError:
            pass  # logging to a file is a convenience; never block the app on it
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
