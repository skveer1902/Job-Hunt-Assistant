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

DEFAULT_MODEL = "claude-sonnet-5-5"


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

    @classmethod
    def from_env(cls, env_file: str | os.PathLike | None = ".env") -> "Settings":
        if env_file and Path(env_file).exists():
            load_dotenv(env_file, override=False)
        return cls(
            api_key=os.getenv("ANTHROPIC_API_KEY") or None,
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
        )


def setup_logging(level: str = "INFO") -> None:
    """Log to stderr only.

    The MCP stdio transport uses stdout for protocol messages, so anything
    printed there would corrupt the connection.
    """
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )
