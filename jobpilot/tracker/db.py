"""F7: application tracker, one row per job.

By default the rows are in a SQLite file in data/ (git-ignored, it's personal data). Online they are
in Postgres, and each account only ever sees its own: every query here filters on `user_id`.

    tracker = Tracker()                     # path from JOBPILOT_DB, default data/jobpilot.db
    app = tracker.add(Application(company="Acme", role="AI Engineer", score=72))
    tracker.set_status(app.id, "applied")   # also stamps date_applied
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sqlalchemy import Engine, delete, func, insert, select, update

from jobpilot.config import get_settings
from jobpilot.db import LOCAL_USER, applications, file_engine, memory_engine
from jobpilot.schemas import Application, ApplicationStatus

STATUSES: tuple[str, ...] = ("saved", "applied", "interview", "rejected", "offer")


class Tracker:
    def __init__(
        self, path: str | Path | None = None, *, engine: Engine | None = None, user_id: int = LOCAL_USER
    ) -> None:
        self._user_id = user_id
        self._private = False  # True: the database is ours alone, so close() discards it
        if engine is None:
            path = path or get_settings().db_path
            self._private = str(path) == ":memory:"
            engine = memory_engine() if self._private else file_engine(path)
        self._engine = engine

    def close(self) -> None:
        if self._private:
            self._engine.dispose()

    # --- conversion ---------------------------------------------------------

    def _to_row(self, app: Application) -> dict:
        row = app.model_dump(mode="json", exclude={"id"})  # dates become ISO text
        return row | {"missing_skills": json.dumps(app.missing_skills), "user_id": self._user_id}

    @staticmethod
    def _from_row(row) -> Application:
        data = dict(row._mapping)
        del data["user_id"]
        data["missing_skills"] = json.loads(data["missing_skills"])
        return Application.model_validate(data)

    def _mine(self, app_id: int):
        return (applications.c.id == app_id) & (applications.c.user_id == self._user_id)

    # --- CRUD ---------------------------------------------------------------

    def add(self, app: Application) -> Application:
        if app.status != "saved" and app.date_applied is None:
            app = app.model_copy(update={"date_applied": app.date_saved})
        with self._engine.begin() as db:
            result = db.execute(insert(applications).values(self._to_row(app)))
        return app.model_copy(update={"id": result.inserted_primary_key[0]})

    def get(self, app_id: int) -> Application:
        with self._engine.connect() as db:
            row = db.execute(select(applications).where(self._mine(app_id))).one_or_none()
        if row is None:
            raise KeyError(f"No application with id {app_id}")
        return self._from_row(row)

    def count(self) -> int:
        query = select(func.count()).select_from(applications).where(applications.c.user_id == self._user_id)
        with self._engine.connect() as db:
            return db.execute(query).scalar_one()

    def list(self, status: ApplicationStatus | None = None) -> list[Application]:
        query = select(applications).where(applications.c.user_id == self._user_id)
        if status:
            query = query.where(applications.c.status == status)
        query = query.order_by(applications.c.date_saved.desc(), applications.c.id.desc())
        with self._engine.connect() as db:
            return [self._from_row(r) for r in db.execute(query)]

    def _change(self, app_id: int, **values) -> None:
        with self._engine.begin() as db:
            if db.execute(update(applications).where(self._mine(app_id)).values(**values)).rowcount == 0:
                raise KeyError(f"No application with id {app_id}")

    def set_status(self, app_id: int, status: ApplicationStatus, on: date | None = None) -> Application:
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}. Use one of: {', '.join(STATUSES)}")
        on = on or date.today()
        date_applied = self.get(app_id).date_applied
        if status == "saved":
            date_applied = None  # moved back: it wasn't sent, so insights must not count it
        elif date_applied is None:
            date_applied = on  # moving past 'saved' means it was sent
        self._change(
            app_id,
            status=status,
            date_applied=date_applied.isoformat() if date_applied else None,
            updated_at=on.isoformat(),
        )
        return self.get(app_id)

    def set_notes(self, app_id: int, notes: str) -> Application:
        self._change(app_id, notes=notes)
        return self.get(app_id)

    def delete(self, app_id: int) -> None:
        with self._engine.begin() as db:
            if db.execute(delete(applications).where(self._mine(app_id))).rowcount == 0:
                raise KeyError(f"No application with id {app_id}")


def application_from_pack(pack, notes: str = "") -> Application:
    """Turn an agent ApplicationPack into a tracker row."""
    return Application(
        company=pack.job.company or "Unknown",
        role=pack.job.title,
        score=pack.match.score,
        missing_skills=pack.match.missing_skills,
        notes=notes,
    )
