"""User accounts: email + password, and login sessions.

Passwords are stored only as salted scrypt hashes. A session is a random token in the browser's
cookie; the database keeps just its SHA-256, so a leaked database can't be used to log in.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
import unicodedata
from collections import deque
from datetime import date

from pydantic import BaseModel
from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from jobpilot.db import applications, sessions, users

SESSION_SECONDS = 30 * 24 * 3600
MIN_PASSWORD, MAX_PASSWORD = 10, 200

# OWASP's low-memory scrypt setting: 16 MB per hash, so it fits a 512 MB server.
SCRYPT = {"n": 2**14, "r": 8, "p": 5, "maxmem": 64 * 1024 * 1024}
_hash_slots = threading.Semaphore(2)

MAX_FAILURES, FAILURE_WINDOW = 10, 15 * 60  # wrong passwords per email
MAX_SIGNUPS, SIGNUP_WINDOW = 30, 3600  # new accounts for the whole site


class AccountError(ValueError):
    """Message is safe to show to the user."""


class TooManyAttempts(AccountError):
    pass


class User(BaseModel):
    id: int
    email: str


# --- passwords ----------------------------------------------------------------------


def _scrypt(password: str, salt: bytes) -> bytes:
    with _hash_slots:
        return hashlib.scrypt(unicodedata.normalize("NFKC", password).encode(), salt=salt, dklen=32, **SCRYPT)


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AccountError(f"Use a password of at most {MAX_PASSWORD} characters.")
    salt = secrets.token_bytes(16)
    return "scrypt$" + "$".join(base64.b64encode(b).decode() for b in (salt, _scrypt(password, salt)))


def check_password(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password[: MAX_PASSWORD + 1], base64.b64decode(salt)), base64.b64decode(digest))


# Checked when the email is unknown, so the reply takes as long as for a real account.
_DUMMY = "scrypt$" + "$".join(base64.b64encode(b"\0" * n).decode() for n in (16, 32))


def clean_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", email):
        raise AccountError("Enter a valid email address.")
    return email


class RateLimit:
    """At most `limit` events per key in `window` seconds. Kept in memory: enough for one server."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        events = self._events.get(key, deque())
        while events and events[0] < time.monotonic() - self.window:
            events.popleft()
        return events

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.limit

    def add(self, key: str) -> None:
        with self._lock:
            if len(self._events) > 10_000:
                self._events = {k: e for k in list(self._events) if (e := self._recent(k))}
            events = self._recent(key)
            events.append(time.monotonic())
            self._events[key] = events

    def clear(self, key: str | None = None) -> None:
        with self._lock:
            self._events.clear() if key is None else self._events.pop(key, None)


failures = RateLimit(MAX_FAILURES, FAILURE_WINDOW)
signups = RateLimit(MAX_SIGNUPS, SIGNUP_WINDOW)


# --- accounts -------------------------------------------------------------------------


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def register(self, email: str, password: str) -> User:
        email = clean_email(email)
        if signups.blocked(""):
            raise TooManyAttempts("Too many new accounts right now. Try again in an hour.")
        hashed = hash_password(password)
        try:
            with self.engine.begin() as db:
                row = db.execute(
                    insert(users).values(email=email, password_hash=hashed, created_at=date.today().isoformat())
                )
        except IntegrityError:
            raise AccountError("That email already has an account. Log in instead.") from None
        signups.add("")
        return User(id=row.inserted_primary_key[0], email=email)

    def login(self, email: str, password: str) -> User:
        email = clean_email(email)
        if failures.blocked(email):
            raise TooManyAttempts("Too many wrong passwords. Try again in 15 minutes.")
        with self.engine.connect() as db:
            row = db.execute(select(users).where(users.c.email == email)).one_or_none()
        if not check_password(password, row.password_hash if row else _DUMMY) or row is None:
            failures.add(email)
            raise AccountError("Wrong email or password.")
        failures.clear(email)
        return User(id=row.id, email=row.email)

    def start_session(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.engine.begin() as db:
            db.execute(delete(sessions).where(sessions.c.expires_at < now))
            db.execute(
                insert(sessions).values(token_hash=_token_hash(token), user_id=user.id, expires_at=now + SESSION_SECONDS)
            )
        return token

    def user_for(self, token: str) -> User | None:
        query = (
            select(users.c.id, users.c.email)
            .join(sessions, sessions.c.user_id == users.c.id)
            .where(sessions.c.token_hash == _token_hash(token), sessions.c.expires_at >= int(time.time()))
        )
        with self.engine.connect() as db:
            row = db.execute(query).one_or_none()
        return User(id=row.id, email=row.email) if row else None

    def end_session(self, token: str) -> None:
        with self.engine.begin() as db:
            db.execute(delete(sessions).where(sessions.c.token_hash == _token_hash(token)))

    def set_password(self, email: str, password: str) -> None:
        """Also logs the account out everywhere."""
        email, hashed = clean_email(email), hash_password(password)
        with self.engine.begin() as db:
            user_id = db.execute(select(users.c.id).where(users.c.email == email)).scalar_one_or_none()
            if user_id is None:
                raise AccountError(f"No account for {email}.")
            db.execute(update(users).where(users.c.id == user_id).values(password_hash=hashed))
            db.execute(delete(sessions).where(sessions.c.user_id == user_id))
        failures.clear(email)

    def delete(self, user: User) -> None:
        """Remove the account and everything it saved."""
        with self.engine.begin() as db:
            db.execute(delete(applications).where(applications.c.user_id == user.id))
            db.execute(delete(sessions).where(sessions.c.user_id == user.id))
            db.execute(delete(users).where(users.c.id == user.id))
