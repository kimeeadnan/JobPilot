"""F7: SQLite application tracker.

One table, one row per job. Uses only the standard library (sqlite3), and the
database file lives in data/ (git-ignored, it's personal data).

    tracker = Tracker()                     # path from JOBPILOT_DB, default data/jobpilot.db
    app = tracker.add(Application(company="Acme", role="AI Engineer", score=72))
    tracker.set_status(app.id, "applied")   # also stamps date_applied
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from jobpilot.config import get_settings
from jobpilot.schemas import Application, ApplicationStatus

STATUSES: tuple[str, ...] = ("saved", "applied", "interview", "rejected", "offer")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    company        TEXT    NOT NULL,
    role           TEXT    NOT NULL,
    score          INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    status         TEXT    NOT NULL DEFAULT 'saved',
    date_saved     TEXT    NOT NULL,
    date_applied   TEXT,
    updated_at     TEXT    NOT NULL,
    missing_skills TEXT    NOT NULL DEFAULT '[]',
    notes          TEXT    NOT NULL DEFAULT ''
)
"""

_COLUMNS = ("company", "role", "score", "status", "date_saved", "date_applied", "updated_at", "missing_skills", "notes")


class Tracker:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path or get_settings().db_path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)  # the API serves requests on several threads
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- conversion ---------------------------------------------------------

    @staticmethod
    def _to_row(app: Application) -> tuple:
        return (
            app.company,
            app.role,
            app.score,
            app.status,
            app.date_saved.isoformat(),
            app.date_applied.isoformat() if app.date_applied else None,
            app.updated_at.isoformat(),
            json.dumps(app.missing_skills),
            app.notes,
        )

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Application:
        data = dict(row)
        data["missing_skills"] = json.loads(data["missing_skills"])
        return Application.model_validate(data)

    # --- CRUD ---------------------------------------------------------------

    def add(self, app: Application) -> Application:
        if app.status in ("applied", "interview", "rejected", "offer") and app.date_applied is None:
            app = app.model_copy(update={"date_applied": app.date_saved})
        cur = self._conn.execute(
            f"INSERT INTO applications ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})",
            self._to_row(app),
        )
        self._conn.commit()
        return app.model_copy(update={"id": cur.lastrowid})

    def get(self, app_id: int) -> Application:
        row = self._conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        if row is None:
            raise KeyError(f"No application with id {app_id}")
        return self._from_row(row)

    def list(self, status: ApplicationStatus | None = None) -> list[Application]:
        sql, args = "SELECT * FROM applications", ()
        if status:
            sql, args = sql + " WHERE status = ?", (status,)
        rows = self._conn.execute(sql + " ORDER BY date_saved DESC, id DESC", args).fetchall()
        return [self._from_row(r) for r in rows]

    def set_status(self, app_id: int, status: ApplicationStatus, on: date | None = None) -> Application:
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}. Use one of: {', '.join(STATUSES)}")
        app = self.get(app_id)
        on = on or date.today()
        date_applied = app.date_applied
        if status == "saved":
            date_applied = None  # moved back: it wasn't sent, so insights must not count it
        elif date_applied is None:
            date_applied = on  # moving past 'saved' means it was sent
        self._conn.execute(
            "UPDATE applications SET status = ?, date_applied = ?, updated_at = ? WHERE id = ?",
            (status, date_applied.isoformat() if date_applied else None, on.isoformat(), app_id),
        )
        self._conn.commit()
        return self.get(app_id)

    def set_notes(self, app_id: int, notes: str) -> Application:
        self.get(app_id)  # raises if missing
        self._conn.execute("UPDATE applications SET notes = ? WHERE id = ?", (notes, app_id))
        self._conn.commit()
        return self.get(app_id)

    def delete(self, app_id: int) -> None:
        if self._conn.execute("DELETE FROM applications WHERE id = ?", (app_id,)).rowcount == 0:
            raise KeyError(f"No application with id {app_id}")
        self._conn.commit()


def application_from_pack(pack, notes: str = "") -> Application:
    """Turn an agent ApplicationPack into a tracker row."""
    return Application(
        company=pack.job.company or "Unknown",
        role=pack.job.title,
        score=pack.match.score,
        missing_skills=pack.match.missing_skills,
        notes=notes,
    )
