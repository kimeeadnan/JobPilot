"""Accounts and per-user trackers, through the API.

Runs on SQLite. To run the same tests on Postgres (the tables are emptied first!):
    TEST_DATABASE_URL=postgresql://... pytest tests/test_accounts.py
"""

import os
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from jobpilot import accounts, db
from jobpilot.api import main as api
from jobpilot.cli import main as cli
from jobpilot.config import get_settings
from jobpilot.tracker.db import Tracker

PASSWORD = "correct horse battery"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/online.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    api._guests.clear()
    accounts.failures.clear()
    accounts.signups.clear()
    e = db.url_engine(url)
    with e.begin() as conn:
        for table in (db.applications, db.sessions, db.users):
            conn.execute(table.delete())
    yield e
    get_settings.cache_clear()


@pytest.fixture
def browser(engine):
    """Each call is a new browser: own cookies, own guest session."""
    made = []

    def new():
        made.append(1)
        return TestClient(api.app, headers={"X-Session-Id": f"browser-{len(made)}"})

    return new


def sign_up(b, email="ali@example.com", password=PASSWORD):
    return b.post("/api/auth/register", json={"email": email, "password": password})


def log_in(b, email="ali@example.com", password=PASSWORD):
    return b.post("/api/auth/login", json={"email": email, "password": password})


def track(b, company="Acme"):
    return b.post("/api/applications", json={"company": company, "role": "AI", "missing_skills": ["AWS"]}).json()["id"]


def companies(b):
    return [a["company"] for a in b.get("/api/applications").json()]


def test_sign_up_saves_across_devices(browser):
    laptop, phone = browser(), browser()
    assert sign_up(laptop, " Ali@Example.com ").json()["email"] == "ali@example.com"
    assert laptop.get("/api/config").json()["user"]["email"] == "ali@example.com"
    assert laptop.get("/api/config").json()["temporary_tracker"] is False
    track(laptop)

    assert companies(phone) == []
    assert log_in(phone, "ALI@example.com").status_code == 200
    assert companies(phone) == ["Acme"]


def test_users_cannot_touch_each_others_applications(browser):
    ali, siti, guest = browser(), browser(), browser()
    sign_up(ali)
    sign_up(siti, "siti@example.com")
    app_id = track(ali, "Secret Co")

    for other in (siti, guest):
        assert companies(other) == []
        assert other.get("/api/insights").json()["total_tracked"] == 0
        assert other.patch(f"/api/applications/{app_id}", json={"status": "offer"}).status_code == 404
        assert other.patch(f"/api/applications/{app_id}", json={"notes": "hi"}).status_code == 404
        assert other.delete(f"/api/applications/{app_id}").status_code == 404
    assert ali.get("/api/applications").json()[0]["status"] == "saved"


def test_guest_work_moves_into_the_account(browser):
    b = browser()
    assert b.get("/api/config").json()["temporary_tracker"] is True
    track(b, "First")
    track(b, "Second")
    sign_up(b)
    assert companies(b) == ["Second", "First"]  # newest first, as before
    b.post("/api/auth/logout")
    assert companies(b) == []  # not left behind for the next person


def test_logout_kills_the_session_itself(browser):
    b = browser()
    sign_up(b)
    stolen = b.cookies[api.COOKIE]
    assert b.post("/api/auth/logout").status_code == 204
    thief = browser()
    thief.cookies.set(api.COOKIE, stolen)
    assert thief.get("/api/config").json()["user"] is None


def test_expired_session(browser, monkeypatch):
    monkeypatch.setattr(accounts, "SESSION_SECONDS", -10)
    b = browser()
    sign_up(b)
    assert b.get("/api/config").json()["user"] is None


@pytest.mark.parametrize(
    "email, password, message",
    [("not-an-email", PASSWORD, "valid email"), ("a@b.co", "short", "at least 10"), ("a@b.co", "x" * 201, "at most 200")],
)
def test_bad_sign_ups(browser, email, password, message):
    r = sign_up(browser(), email, password)
    assert r.status_code == 400 and message in r.json()["detail"]


def test_same_email_twice(browser):
    sign_up(browser())
    r = sign_up(browser(), "ALI@example.com", "another password")
    assert r.status_code == 400 and "already has an account" in r.json()["detail"]


def test_wrong_login_gives_nothing_away_and_is_limited(browser):
    sign_up(browser())
    b = browser()
    wrong, unknown = log_in(b, password="wrong password"), log_in(b, "nobody@example.com")
    assert wrong.status_code == unknown.status_code == 400
    assert wrong.json() == unknown.json()

    for _ in range(accounts.MAX_FAILURES - 1):
        log_in(b, password="wrong password")
    assert log_in(b).status_code == 429  # even the right password, for a while
    assert log_in(b, "nobody@example.com").status_code == 400  # others are unaffected


def test_sign_ups_are_limited(browser, monkeypatch):
    monkeypatch.setattr(accounts.signups, "limit", 1)
    sign_up(browser())
    assert sign_up(browser(), "b@example.com").status_code == 429


def test_change_password(browser):
    here, there = browser(), browser()
    sign_up(here)
    log_in(there)
    body = {"password": "wrong password", "new_password": "a brand new password"}
    assert here.post("/api/auth/password", json=body).status_code == 400
    assert here.post("/api/auth/password", json=body | {"password": PASSWORD}).status_code == 200

    assert here.get("/api/config").json()["user"]  # still in
    assert there.get("/api/config").json()["user"] is None  # logged out
    assert log_in(browser()).status_code == 400
    assert log_in(browser(), password="a brand new password").status_code == 200


def test_delete_account_removes_everything(browser, engine):
    b, other = browser(), browser()
    sign_up(b)
    sign_up(other, "siti@example.com")
    track(b)
    track(other, "Keep")
    assert b.post("/api/auth/delete", json={"password": "wrong password"}).status_code == 400
    assert b.post("/api/auth/delete", json={"password": PASSWORD}).status_code == 204
    with engine.connect() as conn:
        assert [r.email for r in conn.execute(select(db.users))] == ["siti@example.com"]
        assert [r.company for r in conn.execute(select(db.applications))] == ["Keep"]
    assert browser().post("/api/auth/delete", json={"password": PASSWORD}).status_code == 401


def test_database_never_holds_the_password_or_token(browser, engine):
    b = browser()
    sign_up(b)
    with engine.connect() as conn:
        stored = str(conn.execute(select(db.users)).all()) + str(conn.execute(select(db.sessions)).all())
    assert PASSWORD not in stored and b.cookies[api.COOKIE] not in stored


def test_cookie_flags(browser):
    plain = sign_up(browser()).headers["set-cookie"]
    assert "HttpOnly" in plain and "SameSite=lax" in plain and "Secure" not in plain
    https = browser().post("/api/auth/login", json={"email": "ali@example.com", "password": PASSWORD},
                           headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in https.headers["set-cookie"]


def test_tracker_has_a_size_limit(browser, monkeypatch):
    monkeypatch.setattr(api, "MAX_APPLICATIONS", 1)
    b = browser()
    sign_up(b)
    track(b)
    assert b.post("/api/applications", json={"company": "x", "role": "y"}).status_code == 409


def test_cli_reset_password(browser, monkeypatch, capsys):
    sign_up(browser())
    monkeypatch.setattr("getpass.getpass", lambda _: "reset by the owner")
    assert cli(["reset-password", "ali@example.com"]) == 0
    assert log_in(browser(), password="reset by the owner").status_code == 200
    assert cli(["reset-password", "nobody@example.com"]) == 1
    assert "No account" in capsys.readouterr().err


def test_accounts_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("JOBPILOT_DB", str(tmp_path / "t.db"))
    get_settings.cache_clear()
    assert sign_up(TestClient(api.app)).status_code == 404
    get_settings.cache_clear()


def test_database_down_is_a_clean_error(browser, monkeypatch):
    b = browser()
    sign_up(b)
    db.url_engine(get_settings().database_url)

    def down(_):
        from sqlalchemy.exc import OperationalError

        raise OperationalError("select", {}, Exception("secret host name"))

    monkeypatch.setattr(api, "url_engine", down)
    r = b.get("/api/applications")
    assert r.status_code == 503 and "secret" not in r.text


def test_old_tracker_file_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE applications (id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT NOT NULL, role TEXT NOT NULL,"
        " score INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'saved', date_saved TEXT NOT NULL, date_applied TEXT,"
        " updated_at TEXT NOT NULL, missing_skills TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '')"
    )
    old.execute("INSERT INTO applications (company, role, score, date_saved, updated_at)"
                " VALUES ('Old Co', 'Dev', 50, '2026-12-01', '2026-12-01')")
    old.commit()
    old.close()
    t = Tracker(path)
    assert [a.company for a in t.list()] == ["Old Co"]
    assert t.set_status(1, "applied").status == "applied"
