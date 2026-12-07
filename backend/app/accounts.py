"""Local account storage and server-side session validation."""

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException, Request, Response

SESSION_COOKIE = "stegoshield_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
APP_ORIGIN = os.getenv("STEGO_APP_ORIGIN", "http://localhost:3000").rstrip("/")
SECURE_COOKIE = APP_ORIGIN.startswith("https://")
DATABASE = Path(os.getenv("STEGO_AUTH_DB", Path(__file__).resolve().parents[2] / "data" / "accounts.sqlite3"))


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT,
                google_sub TEXT UNIQUE
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires INTEGER NOT NULL
            );
        """)
        with connection:
            yield connection
    finally:
        connection.close()


def password_digest(password: str, salt: bytes) -> str:
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return salt.hex() + ":" + digest.hex()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_session(request: Request, response: Response, user_id: int):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with database() as db:
        db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        previous = request.cookies.get(SESSION_COOKIE)
        if previous:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(previous),))
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            (token_hash(token), user_id, now + SESSION_SECONDS),
        )
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_SECONDS,
        secure=SECURE_COOKIE, httponly=True, samesite="lax",
    )


def require_origin(request: Request):
    origin = request.headers.get("origin")
    allowed = {APP_ORIGIN}
    if APP_ORIGIN == "http://localhost:3000":
        allowed.add("http://127.0.0.1:3000")
    if origin not in allowed:
        raise HTTPException(403, "This request must originate from the StegoShield workspace.")


def current_user(request: Request) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with database() as db:
            user = db.execute(
                """SELECT users.id, users.email FROM users
                   JOIN sessions ON sessions.user_id = users.id
                   WHERE sessions.token_hash = ? AND sessions.expires > ?""",
                (token_hash(token), int(time.time())),
            ).fetchone()
        if user:
            return dict(user)
    raise HTTPException(401, "Sign in to continue.", headers={"Cache-Control": "no-store"})
