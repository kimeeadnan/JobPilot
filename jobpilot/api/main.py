"""HTTP API used by the Next.js UI in web/.

    uvicorn jobpilot.api.main:app --reload

A thin layer: every endpoint calls the same functions as the CLI. The server keeps no resume;
the browser holds the parsed profile and sends it with each analysis.
"""

from __future__ import annotations

import dataclasses
import json
import queue
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from jobpilot.agent.orchestrator import Agent, ApplicationPack
from jobpilot.cli import format_pack
from jobpilot.config import ConfigError, get_settings
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import Application, ApplicationStatus, ResumeProfile
from jobpilot.tools.resume_parser import parse_resume
from jobpilot.tracker.db import Tracker
from jobpilot.tracker.insights import WeeklyInsights, weekly_insights

MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_JD_CHARS = 30_000
RESUME_TYPES = {".pdf", ".txt", ".md"}
HEARTBEAT_SECONDS = 10.0  # rate-limit waits can be long; keeps proxies from closing the stream
MAX_SESSIONS = 200

app = FastAPI(title="JobPilot API")


# --- errors: always {"detail": "<message the user can read>"} --------------------


@app.exception_handler(ConfigError)
def _config_error(_: Request, err: ConfigError) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=400)


@app.exception_handler(LLMError)
def _llm_error(_: Request, err: LLMError) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=502)


# --- dependencies ------------------------------------------------------------------


def llm_client(x_gemini_key: Annotated[str | None, Header()] = None) -> LLMClient:
    """The visitor's own key if they sent one, else the server's."""
    settings = get_settings()
    if x_gemini_key:
        settings = dataclasses.replace(settings, gemini_api_key=x_gemini_key)
    elif not settings.gemini_api_key:
        raise ConfigError("Add your Gemini API key first.")
    return get_client(settings)


_sessions: OrderedDict[str, Tracker] = OrderedDict()
_sessions_lock = threading.Lock()


def tracker(x_session_id: Annotated[str | None, Header(max_length=100)] = None) -> Iterator[Tracker]:
    """A file database belongs to the one person running the app. With JOBPILOT_DB=:memory:
    (public demo) each browser gets its own temporary tracker, so visitors never see each other's."""
    path = get_settings().db_path
    if path != ":memory:":
        t = Tracker(path)
        try:
            yield t
        finally:
            t.close()
        return

    if not x_session_id:
        raise HTTPException(400, "Missing session id.")
    with _sessions_lock:
        t = _sessions.get(x_session_id) or Tracker(":memory:")
        _sessions[x_session_id] = t
        _sessions.move_to_end(x_session_id)
        while len(_sessions) > MAX_SESSIONS:
            _sessions.popitem(last=False)[1].close()
        yield t


Client = Annotated[LLMClient, Depends(llm_client)]
# scope="function": commit and close before the response is sent, so a refetch sees the change.
Db = Annotated[Tracker, Depends(tracker, scope="function")]


# --- analyze ------------------------------------------------------------------------


class AppConfig(BaseModel):
    has_key: bool
    temporary_tracker: bool


class AnalyzeRequest(BaseModel):
    jd: str = Field(max_length=MAX_JD_CHARS)
    resume: ResumeProfile
    force: bool = False


@app.get("/api/config")
def config() -> AppConfig:
    s = get_settings()
    return AppConfig(has_key=bool(s.gemini_api_key), temporary_tracker=s.db_path == ":memory:")


@app.post("/api/resume")
def upload_resume(file: Annotated[UploadFile, File()], client: Client) -> ResumeProfile:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in RESUME_TYPES:
        raise HTTPException(422, "Use a PDF, TXT or MD file.")
    data = file.file.read(MAX_RESUME_BYTES + 1)
    if len(data) > MAX_RESUME_BYTES:
        raise HTTPException(413, "That file is over 5 MB.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"resume{suffix}"
        path.write_bytes(data)
        try:
            return parse_resume(path, client)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err


class _Cancelled(Exception):
    """The browser went away; stop spending LLM calls."""


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest, client: Client) -> StreamingResponse:
    """Streams one JSON object per line: {"type": "step"|"ping"|"result"|"error", ...}."""
    events: queue.Queue[dict] = queue.Queue()
    cancelled = threading.Event()

    def on_step(message: str) -> None:
        if cancelled.is_set():
            raise _Cancelled
        events.put({"type": "step", "message": message})

    def work() -> None:
        try:
            pack = Agent(client=client, on_step=on_step).run(body.jd, body.resume, force=body.force)
            events.put({"type": "result", "pack": pack.model_dump(mode="json")})
        except _Cancelled:
            pass
        except (LLMError, ConfigError, ValueError) as err:
            events.put({"type": "error", "message": str(err)})
        except Exception:
            events.put({"type": "error", "message": "Something went wrong on the server. Check its log."})
            raise

    def stream() -> Iterator[str]:
        threading.Thread(target=work, daemon=True).start()
        try:
            while True:
                try:
                    event = events.get(timeout=HEARTBEAT_SECONDS)
                except queue.Empty:
                    event = {"type": "ping"}
                yield json.dumps(event) + "\n"
                if event["type"] in ("result", "error"):
                    return
        finally:
            cancelled.set()

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store, no-transform"}
    )


@app.post("/api/report", response_class=PlainTextResponse)
def report(pack: ApplicationPack) -> str:
    """The Markdown report, same as `python -m jobpilot run --out`."""
    return format_pack(pack)


# --- tracker --------------------------------------------------------------------------


class NewApplication(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=200)
    score: int = Field(default=0, ge=0, le=100)
    status: ApplicationStatus = "saved"
    missing_skills: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=5000)


class ApplicationChange(BaseModel):
    status: ApplicationStatus | None = None
    notes: str | None = Field(default=None, max_length=5000)


def _find(db: Tracker, app_id: int) -> Application:
    try:
        return db.get(app_id)
    except KeyError:
        raise HTTPException(404, "That application no longer exists.") from None


@app.get("/api/applications")
def list_applications(db: Db) -> list[Application]:
    return db.list()


@app.post("/api/applications", status_code=201)
def add_application(body: NewApplication, db: Db) -> Application:
    return db.add(Application(**body.model_dump()))


@app.patch("/api/applications/{app_id}")
def change_application(app_id: int, body: ApplicationChange, db: Db) -> Application:
    current = _find(db, app_id)
    if body.status is not None and body.status != current.status:
        db.set_status(app_id, body.status)
    if body.notes is not None:
        db.set_notes(app_id, body.notes)
    return db.get(app_id)


@app.delete("/api/applications/{app_id}", status_code=204)
def delete_application(app_id: int, db: Db) -> None:
    _find(db, app_id)
    db.delete(app_id)


@app.get("/api/insights")
def insights(db: Db) -> WeeklyInsights:
    return weekly_insights(db.list())
