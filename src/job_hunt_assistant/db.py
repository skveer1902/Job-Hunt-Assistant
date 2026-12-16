"""SQLite storage for applications, their status history and cover letters."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .errors import InvalidInputError, NotFoundError

log = logging.getLogger(__name__)

STATUSES = ("saved", "applied", "interviewing", "offer", "rejected", "withdrawn")
LETTER_STATUSES = ("pending", "approved", "rejected")

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    url         TEXT UNIQUE,
    status      TEXT NOT NULL DEFAULT 'saved',
    match_score INTEGER,
    notes       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS status_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    status         TEXT NOT NULL,
    changed_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_companies (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL,
    board    TEXT NOT NULL,
    slug     TEXT NOT NULL,
    added_at TEXT NOT NULL,
    UNIQUE (board, slug)
);

CREATE TABLE IF NOT EXISTS email_jobs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_key        TEXT NOT NULL UNIQUE,
    source         TEXT NOT NULL,
    title          TEXT NOT NULL,
    company        TEXT NOT NULL,
    location       TEXT,
    url            TEXT,
    snippet        TEXT,
    alert_name     TEXT,
    fit            INTEGER NOT NULL DEFAULT 0,
    reasons        TEXT,
    senior         INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'new',
    times_seen     INTEGER NOT NULL DEFAULT 1,
    received_at    TEXT,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS email_seen (
    message_id TEXT PRIMARY KEY,
    jobs_found INTEGER NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id     TEXT NOT NULL UNIQUE,
    kind           TEXT,
    company        TEXT,
    role           TEXT,
    evidence       TEXT,
    subject        TEXT,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    action         TEXT NOT NULL,
    received_at    TEXT,
    checked_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cover_letters (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    company        TEXT NOT NULL,
    title          TEXT NOT NULL,
    body           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    file_path      TEXT,
    created_at     TEXT NOT NULL,
    decided_at     TEXT
);
"""

# Columns added after the first release. Older databases get them on startup.
EXTRA_COLUMNS = {
    "location": "TEXT",
    "description": "TEXT",
    "match_json": "TEXT",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _require_text(value: str | None, name: str) -> str:
    if value is None or not str(value).strip():
        raise InvalidInputError(f"'{name}' must not be empty.")
    return str(value).strip()


def _check_status(status: str) -> str:
    status = (status or "").strip().lower()
    if status not in STATUSES:
        raise InvalidInputError(
            f"Unknown status '{status}'. Use one of: {', '.join(STATUSES)}."
        )
    return status


def _check_score(score: int | None) -> int | None:
    if score is None:
        return None
    try:
        score = int(score)
    except (TypeError, ValueError):
        raise InvalidInputError("'match_score' must be a whole number from 0 to 100.")
    if not 0 <= score <= 100:
        raise InvalidInputError("'match_score' must be between 0 and 100.")
    return score


class ApplicationStore:
    """Thin data-access layer. One short-lived connection per operation."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            existing = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
            for column, kind in EXTRA_COLUMNS.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE applications ADD COLUMN {column} {kind}")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ----- applications -------------------------------------------------

    def save_application(
        self,
        company: str,
        title: str,
        url: str | None = None,
        status: str = "saved",
        match_score: int | None = None,
        notes: str | None = None,
        location: str | None = None,
        description: str | None = None,
        match: dict | None = None,
        changed_at: str | None = None,
    ) -> dict[str, Any]:
        """Insert an application, or update it if the same URL was saved before."""
        company = _require_text(company, "company")
        title = _require_text(title, "title")
        status = _check_status(status)
        match_score = _check_score(match_score)
        url = url.strip() if url and url.strip() else None
        match_json = json.dumps(match) if match else None
        now = _now()
        when = changed_at or now

        with self._connect() as conn:
            existing = None
            if url:
                existing = conn.execute(
                    "SELECT * FROM applications WHERE url = ?", (url,)
                ).fetchone()

            if existing:
                app_id = existing["id"]
                conn.execute(
                    """UPDATE applications
                       SET company = ?, title = ?, status = ?,
                           match_score = COALESCE(?, match_score),
                           notes = COALESCE(?, notes), location = COALESCE(?, location),
                           description = COALESCE(?, description),
                           match_json = COALESCE(?, match_json), updated_at = ?
                       WHERE id = ?""",
                    (company, title, status, match_score, notes, location, description,
                     match_json, now, app_id),
                )
                created = False
                status_changed = existing["status"] != status
            else:
                cur = conn.execute(
                    """INSERT INTO applications
                       (company, title, url, status, match_score, notes, location, description,
                        match_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (company, title, url, status, match_score, notes, location, description,
                     match_json, now, now),
                )
                app_id = cur.lastrowid
                created = True
                status_changed = True

            if status_changed:
                conn.execute(
                    "INSERT INTO status_history (application_id, status, changed_at) VALUES (?, ?, ?)",
                    (app_id, status, when),
                )

        log.info("%s application %s (%s at %s)", "Saved" if created else "Updated", app_id, title, company)
        result = self.get_application(app_id)
        result["created"] = created
        return result

    def undo_status(self, application_id: int, wrong_status: str, event_kind: str | None) -> list[str]:
        """Remove a status that was wrong (e.g. an email misread as a rejection) from the
        history, so stats don't count it, and mark the emails behind it as corrected.
        Returns the statuses left in the history."""
        with self._connect() as conn:
            conn.execute("DELETE FROM status_history WHERE application_id = ? AND status = ?",
                         (application_id, wrong_status))
            if event_kind:
                conn.execute("UPDATE app_events SET action = 'corrected' WHERE application_id = ? AND kind = ?",
                             (application_id, event_kind))
            return [r["status"] for r in conn.execute(
                "SELECT status FROM status_history WHERE application_id = ? ORDER BY changed_at, id",
                (application_id,))]

    def set_status_only(self, application_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE applications SET status = ?, updated_at = ? WHERE id = ?",
                         (_check_status(status), _now(), application_id))

    def update_status(self, application_id: int, status: str, notes: str | None = None,
                      changed_at: str | None = None) -> dict[str, Any]:
        status = _check_status(status)
        now = _now()
        when = changed_at or now
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM applications WHERE id = ?", (application_id,)
            ).fetchone()
            if not row:
                raise NotFoundError(f"No application with id {application_id}.")
            conn.execute(
                "UPDATE applications SET status = ?, notes = COALESCE(?, notes), updated_at = ? WHERE id = ?",
                (status, notes, now, application_id),
            )
            conn.execute(
                "INSERT INTO status_history (application_id, status, changed_at) VALUES (?, ?, ?)",
                (application_id, status, when),
            )
        log.info("Application %s is now '%s'", application_id, status)
        return self.get_application(application_id)

    def get_application(self, application_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id = ?", (application_id,)
            ).fetchone()
            if not row:
                raise NotFoundError(f"No application with id {application_id}.")
            history = conn.execute(
                "SELECT status, changed_at FROM status_history WHERE application_id = ? ORDER BY id",
                (application_id,),
            ).fetchall()
        app = _decode(row)
        app["history"] = [dict(h) for h in history]
        return app

    def list_applications(self, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM applications"
        params: tuple = ()
        if status:
            query += " WHERE status = ?"
            params = (_check_status(status),)
        query += " ORDER BY updated_at DESC, id DESC"
        with self._connect() as conn:
            return [_decode(r) for r in conn.execute(query, params).fetchall()]

    def update_notes(self, application_id: int, notes: str) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE applications SET notes = ?, updated_at = ? WHERE id = ?",
                (notes, _now(), application_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"No application with id {application_id}.")
        return self.get_application(application_id)

    def delete_application(self, application_id: int) -> None:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM applications WHERE id = ?", (application_id,))
            if cur.rowcount == 0:
                raise NotFoundError(f"No application with id {application_id}.")
        log.info("Deleted application %s", application_id)

    def saved_urls(self) -> set[str]:
        with self._connect() as conn:
            return {r["url"] for r in conn.execute("SELECT url FROM applications WHERE url IS NOT NULL")}

    # ----- company watchlist ----------------------------------------------

    def add_company(self, name: str, board: str, slug: str) -> dict[str, Any]:
        name = _require_text(name, "name")
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO watch_companies (name, board, slug, added_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(board, slug) DO UPDATE SET name = excluded.name""",
                (name, board, slug, _now()),
            )
            row = conn.execute(
                "SELECT * FROM watch_companies WHERE board = ? AND slug = ?", (board, slug)
            ).fetchone()
        return dict(row)

    def list_companies(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM watch_companies ORDER BY name COLLATE NOCASE")]

    def remove_company(self, company_id: int) -> None:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM watch_companies WHERE id = ?", (company_id,))
            if cur.rowcount == 0:
                raise NotFoundError(f"No watched company with id {company_id}.")

    # ----- settings ----------------------------------------------------------

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    # ----- jobs from email --------------------------------------------------

    def seen_message_ids(self) -> set[str]:
        with self._connect() as conn:
            return {r["message_id"] for r in conn.execute("SELECT message_id FROM email_seen")}

    def mark_message_seen(self, message_id: str, jobs_found: int) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO email_seen (message_id, jobs_found, checked_at) VALUES (?, ?, ?)",
                         (message_id, jobs_found, _now()))

    def upsert_email_job(self, job: dict[str, Any], received_at: str | None) -> bool:
        """Store a job from an alert. Returns True if it's new."""
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM email_jobs WHERE job_key = ?", (job["key"],)).fetchone()
            if row:
                conn.execute(
                    """UPDATE email_jobs SET times_seen = times_seen + 1,
                       received_at = MAX(COALESCE(received_at, ''), COALESCE(?, '')) WHERE id = ?""",
                    (received_at, row["id"]),
                )
                return False
            conn.execute(
                """INSERT INTO email_jobs (job_key, source, title, company, location, url, snippet,
                   alert_name, fit, reasons, senior, received_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (job["key"], job["source"], job["title"], job["company"], job.get("location"),
                 job.get("url"), job.get("snippet"), job.get("alert_name"), job["fit"],
                 json.dumps(job.get("reasons", [])), int(job.get("senior", False)), received_at),
            )
            return True

    def all_email_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [_decode_email_job(r) for r in conn.execute("SELECT * FROM email_jobs")]

    def update_email_job_fit(self, job_id: int, fit: int, reasons: list[str], senior: bool) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE email_jobs SET fit = ?, reasons = ?, senior = ? WHERE id = ?",
                         (fit, json.dumps(reasons), int(senior), job_id))

    def list_email_jobs(self, min_fit: int = 0, offset: int = 0, limit: int = 20,
                        status: str = "new") -> dict[str, Any]:
        where = "status = ? AND fit >= ?"
        params: list[Any] = [status, min_fit]
        with self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM email_jobs WHERE {where}", params).fetchone()[0]
            hidden = conn.execute("SELECT COUNT(*) FROM email_jobs WHERE status = ? AND fit < ?",
                                  [status, min_fit]).fetchone()[0]
            rows = conn.execute(
                f"""SELECT * FROM email_jobs WHERE {where}
                    ORDER BY fit DESC, received_at DESC, id DESC LIMIT ? OFFSET ?""",
                params + [limit, max(0, offset)],
            ).fetchall()
        return {"jobs": [_decode_email_job(r) for r in rows], "total": total, "hidden": hidden,
                "offset": offset, "has_more": offset + limit < total}

    def get_email_job(self, job_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM email_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise NotFoundError(f"No job from email with id {job_id}.")
        return _decode_email_job(row)

    def set_email_job_status(self, job_id: int, status: str, application_id: int | None = None) -> None:
        if status not in ("new", "added", "dismissed"):
            raise InvalidInputError(f"Unknown status '{status}'.")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE email_jobs SET status = ?, application_id = COALESCE(?, application_id) WHERE id = ?",
                (status, application_id, job_id))
            if cur.rowcount == 0:
                raise NotFoundError(f"No job from email with id {job_id}.")

    # ----- application updates from email ------------------------------------

    def event_message_ids(self) -> set[str]:
        with self._connect() as conn:
            return {r["message_id"] for r in conn.execute("SELECT message_id FROM app_events")}

    def add_event(self, message_id: str, action: str, kind: str | None = None, company: str | None = None,
                  role: str | None = None, evidence: str | None = None, subject: str | None = None,
                  application_id: int | None = None, received_at: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO app_events (message_id, kind, company, role, evidence, subject,
                   application_id, action, received_at, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (message_id, kind, company, role, evidence, (subject or "")[:200], application_id, action,
                 received_at, _now()),
            )

    def recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT e.*, a.title AS app_title, a.company AS app_company, a.status AS app_status
                   FROM app_events e LEFT JOIN applications a ON a.id = e.application_id
                   WHERE e.action != 'ignored' ORDER BY COALESCE(e.received_at, e.checked_at) DESC LIMIT ?""",
                (limit,))]

    def all_history(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT application_id, status, changed_at FROM status_history ORDER BY changed_at, id")]

    def email_job_dates(self) -> list[str]:
        with self._connect() as conn:
            return [r["received_at"] for r in conn.execute(
                "SELECT received_at FROM email_jobs WHERE received_at IS NOT NULL")]

    def alert_names(self) -> list[str]:
        with self._connect() as conn:
            return [r["alert_name"] for r in conn.execute(
                "SELECT alert_name, COUNT(*) n FROM email_jobs WHERE alert_name IS NOT NULL "
                "GROUP BY alert_name ORDER BY n DESC")]

    def summary(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM applications GROUP BY status"
            ).fetchall()
        counts = {s: 0 for s in STATUSES}
        counts.update({r["status"]: r["n"] for r in rows})
        return counts

    # ----- cover letters ------------------------------------------------

    def add_letter_draft(
        self, company: str, title: str, body: str, application_id: int | None = None
    ) -> dict[str, Any]:
        body = _require_text(body, "body")
        if application_id is not None:
            self.get_application(application_id)  # raises if it doesn't exist
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO cover_letters (application_id, company, title, body, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (application_id, _require_text(company, "company"), _require_text(title, "title"), body, _now()),
            )
            draft_id = cur.lastrowid
        return self.get_letter(draft_id)

    def get_letter(self, draft_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM cover_letters WHERE id = ?", (draft_id,)).fetchone()
        if not row:
            raise NotFoundError(f"No cover letter draft with id {draft_id}.")
        return dict(row)

    def list_letters(self, status: str | None = None,
                     application_id: int | None = None) -> list[dict[str, Any]]:
        clauses, params = [], []
        if status:
            if status not in LETTER_STATUSES:
                raise InvalidInputError(f"Unknown letter status '{status}'.")
            clauses.append("status = ?")
            params.append(status)
        if application_id is not None:
            clauses.append("application_id = ?")
            params.append(application_id)
        query = "SELECT * FROM cover_letters"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query + " ORDER BY id DESC", params).fetchall()]

    def decide_letter(
        self, draft_id: int, status: str, body: str | None = None, file_path: str | None = None
    ) -> dict[str, Any]:
        if status not in ("approved", "rejected"):
            raise InvalidInputError("A draft can only be 'approved' or 'rejected'.")
        letter = self.get_letter(draft_id)
        if letter["status"] != "pending":
            raise InvalidInputError(f"Draft {draft_id} was already {letter['status']}.")
        with self._connect() as conn:
            conn.execute(
                """UPDATE cover_letters
                   SET status = ?, body = COALESCE(?, body), file_path = ?, decided_at = ?
                   WHERE id = ?""",
                (status, body, file_path, _now(), draft_id),
            )
        return self.get_letter(draft_id)


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    app = dict(row)
    raw = app.pop("match_json", None)
    try:
        app["match"] = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        app["match"] = None
    return app


def _decode_email_job(row: sqlite3.Row) -> dict[str, Any]:
    job = dict(row)
    try:
        job["reasons"] = json.loads(job.get("reasons") or "[]")
    except json.JSONDecodeError:
        job["reasons"] = []
    job["senior"] = bool(job.get("senior"))
    return job
