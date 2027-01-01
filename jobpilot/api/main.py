"""HTTP API used by the Next.js UI in web/.

    uvicorn jobpilot.api.main:app --reload

A thin layer: every endpoint calls the same functions as the CLI. The server keeps no resume;
the browser holds the parsed profile and sends it with each analysis.

Who owns the tracker depends on the settings:
    default             one person on their own computer, no login, SQLite file
    DATABASE_URL        accounts, each with its own saved tracker; visitors who aren't logged in are guests
    JOBPILOT_DB=:memory:  guests only
A guest gets a temporary tracker tied to their browser, so nobody sees anyone else's.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import queue
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from jobpilot.accounts import SESSION_SECONDS, AccountError, Accounts, TooManyAttempts, User
from jobpilot.agent.orchestrator import Agent, ApplicationPack
from jobpilot.cli import format_pack
from jobpilot.config import ConfigError, get_settings
from jobpilot.db import url_engine
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import Application, ApplicationStatus, ResumeProfile
from jobpilot.tools.resume_parser import parse_resume
from jobpilot.tracker.db import Tracker
from jobpilot.tracker.insights import WeeklyInsights, weekly_insights

MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_JD_CHARS = 30_000
RESUME_TYPES = {".pdf", ".txt", ".md"}
HEARTBEAT_SECONDS = 10.0  # rate-limit waits can be long; keeps proxies from closing the stream
MAX_GUESTS = 200
MAX_APPLICATIONS = 1000  # per tracker
COOKIE = "jobpilot_session"

log = logging.getLogger(__name__)
app = FastAPI(title="JobPilot API")


# --- errors: always {"detail": "<message the user can read>"} --------------------


@app.exception_handler(ConfigError)
def _config_error(_: Request, err: ConfigError) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=400)


@app.exception_handler(LLMError)
def _llm_error(_: Request, err: LLMError) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=502)


@app.exception_handler(AccountError)
def _account_error(_: Request, err: AccountError) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=429 if isinstance(err, TooManyAttempts) else 400)


@app.exception_handler(SQLAlchemyError)
def _database_error(_: Request, err: SQLAlchemyError) -> JSONResponse:
    log.error("Database error", exc_info=err)
    return JSONResponse({"detail": "The database isn't responding. Try again in a minute."}, status_code=503)


# --- dependencies ------------------------------------------------------------------


def llm_client(x_gemini_key: Annotated[str | None, Header()] = None) -> LLMClient:
    """The visitor's own key if they sent one, else the server's."""
    settings = get_settings()
    if x_gemini_key:
        settings = dataclasses.replace(settings, gemini_api_key=x_gemini_key)
    elif not settings.gemini_api_key:
        raise ConfigError("Add your Gemini API key first.")
    return get_client(settings)


def accounts() -> Accounts:
    url = get_settings().database_url
    if not url:
        raise HTTPException(404, "Accounts are turned off here.")
    return Accounts(url_engine(url))


def current_user(jobpilot_session: Annotated[str | None, Cookie()] = None) -> User | None:
    if not jobpilot_session or not get_settings().database_url:
        return None
    return accounts().user_for(jobpilot_session)


Users = Annotated[Accounts, Depends(accounts)]
CurrentUser = Annotated[User | None, Depends(current_user)]
SessionId = Annotated[str | None, Header(alias="X-Session-Id", max_length=100)]

_guests: OrderedDict[str, Tracker] = OrderedDict()
_guests_lock = threading.Lock()


def tracker(user: CurrentUser, x_session_id: SessionId = None) -> Iterator[Tracker]:
    s = get_settings()
    if user:
        yield Tracker(engine=url_engine(s.database_url), user_id=user.id)
        return
    if not s.database_url and s.db_path != ":memory:":
        yield Tracker(s.db_path)
        return

    if not x_session_id:
        raise HTTPException(400, "Missing session id.")
    with _guests_lock:
        t = _guests.get(x_session_id) or Tracker(":memory:")
        _guests[x_session_id] = t
        _guests.move_to_end(x_session_id)
        while len(_guests) > MAX_GUESTS:
            _guests.popitem(last=False)[1].close()
        yield t


def _keep_guest_work(x_session_id: str | None, user: User) -> None:
    """What someone tracked before logging in moves to their account."""
    with _guests_lock:
        guest = _guests.pop(x_session_id or "", None)
        if guest is None:
            return
        mine = Tracker(engine=url_engine(get_settings().database_url), user_id=user.id)
        room = MAX_APPLICATIONS - mine.count()
        for app_ in reversed(guest.list()[: max(0, room)]):  # oldest first, to keep the order
            mine.add(app_)
        guest.close()


Client = Annotated[LLMClient, Depends(llm_client)]
# scope="function": release the guest lock before the response is sent.
Db = Annotated[Tracker, Depends(tracker, scope="function")]


# --- analyze ------------------------------------------------------------------------


class AppConfig(BaseModel):
    has_key: bool
    accounts: bool  # sign-up and login are available
    user: User | None
    temporary_tracker: bool  # what this visitor saves won't be kept


class AnalyzeRequest(BaseModel):
    jd: str = Field(max_length=MAX_JD_CHARS)
    resume: ResumeProfile
    force: bool = False


@app.get("/api/config")
def config(user: CurrentUser) -> AppConfig:
    s = get_settings()
    return AppConfig(
        has_key=bool(s.gemini_api_key),
        accounts=bool(s.database_url),
        user=user,
        temporary_tracker=user is None and (bool(s.database_url) or s.db_path == ":memory:"),
    )


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}


# --- accounts -----------------------------------------------------------------------


class Credentials(BaseModel):
    email: str = Field(max_length=300)
    password: str = Field(max_length=1000)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=1000)


class PasswordChange(PasswordOnly):
    new_password: str = Field(max_length=1000)


def _log_in(user: User, db: Accounts, request: Request, response: Response) -> User:
    response.set_cookie(
        COOKIE,
        db.start_session(user),
        max_age=SESSION_SECONDS,
        httponly=True,  # page scripts can't read it
        samesite="lax",  # other sites can't use it to change anything
        secure=request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https",
    )
    return user


def _required(user: CurrentUser) -> User:
    if user is None:
        raise HTTPException(401, "Log in first.")
    return user


LoggedIn = Annotated[User, Depends(_required)]


@app.post("/api/auth/register", status_code=201)
def register(body: Credentials, db: Users, request: Request, response: Response, x_session_id: SessionId = None) -> User:
    user = db.register(body.email, body.password)
    _keep_guest_work(x_session_id, user)
    return _log_in(user, db, request, response)


@app.post("/api/auth/login")
def login(body: Credentials, db: Users, request: Request, response: Response, x_session_id: SessionId = None) -> User:
    user = db.login(body.email, body.password)
    _keep_guest_work(x_session_id, user)
    return _log_in(user, db, request, response)


@app.post("/api/auth/logout", status_code=204)
def logout(db: Users, response: Response, jobpilot_session: Annotated[str | None, Cookie()] = None) -> None:
    if jobpilot_session:
        db.end_session(jobpilot_session)
    response.delete_cookie(COOKIE)


@app.post("/api/auth/password")
def change_password(body: PasswordChange, user: LoggedIn, db: Users, request: Request, response: Response) -> User:
    db.login(user.email, body.password)  # must know the current one
    db.set_password(user.email, body.new_password)  # logs out every device...
    return _log_in(user, db, request, response)  # ...except this one


@app.post("/api/auth/delete", status_code=204)
def delete_account(body: PasswordOnly, user: LoggedIn, db: Users, response: Response) -> None:
    db.login(user.email, body.password)
    db.delete(user)
    response.delete_cookie(COOKIE)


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
    missing_skills: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=100)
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
    if db.count() >= MAX_APPLICATIONS:
        raise HTTPException(409, "Your tracker is full. Delete some old applications first.")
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
