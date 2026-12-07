"""Account endpoints and Google OpenID Connect sign-in."""

import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request as GoogleRequest, urlopen

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ..accounts import (
    APP_ORIGIN, SECURE_COOKIE, SESSION_COOKIE, current_user, database,
    issue_session, password_digest, require_origin, token_hash,
)

router = APIRouter(prefix="/api/auth", tags=["accounts"])
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_CALLBACK = f"{APP_ORIGIN}/api/auth/google/callback"
GOOGLE_COOKIE = "stegoshield_google_flow"


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


@router.get("/session")
def session(response: Response, user: dict = Depends(current_user)):
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post("/signup", status_code=201, dependencies=[Depends(require_origin)])
def signup(data: Credentials, request: Request, response: Response):
    email = data.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(data.password) < 12:
        raise HTTPException(400, "Enter a valid email and a password with at least 12 characters.")
    digest = password_digest(data.password, secrets.token_bytes(16))
    try:
        with database() as db:
            user_id = db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)", (email, digest)
            ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "An account already exists for this email. Sign in instead.") from None
    issue_session(request, response, user_id)
    return {"email": email}


@router.post("/login", dependencies=[Depends(require_origin)])
def login(data: Credentials, request: Request, response: Response):
    email = data.email.strip().lower()
    with database() as db:
        user = db.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    stored = user["password_hash"] if user else None
    salt = bytes.fromhex(stored.split(":", 1)[0]) if stored else bytes(16)
    digest = password_digest(data.password, salt)
    if not stored or not secrets.compare_digest(digest, stored):
        raise HTTPException(401, "Email or password is incorrect.")
    issue_session(request, response, user["id"])
    return {"email": email}


@router.post("/logout", dependencies=[Depends(require_origin)])
def logout(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with database() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, secure=SECURE_COOKIE, httponly=True, samesite="lax")
    return response


@router.get("/google/status")
def google_status():
    return {"enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)}


@router.get("/google")
def google_start():
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        return RedirectResponse(f"{APP_ORIGIN}/?auth=google-unavailable")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({
        "client_id": GOOGLE_CLIENT_ID, "redirect_uri": GOOGLE_CALLBACK,
        "response_type": "code", "scope": "openid email profile", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    response = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}")
    response.set_cookie(
        GOOGLE_COOKIE, f"{state}.{verifier}", max_age=600, path="/api/auth/google/callback",
        secure=SECURE_COOKIE, httponly=True, samesite="lax",
    )
    return response


def google_profile(code: str, verifier: str):
    body = urlencode({
        "code": code, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
        "redirect_uri": GOOGLE_CALLBACK, "grant_type": "authorization_code", "code_verifier": verifier,
    }).encode()
    token_request = GoogleRequest(
        "https://oauth2.googleapis.com/token", body,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urlopen(token_request, timeout=10) as result:
        token = json.load(result)["access_token"]
    profile_request = GoogleRequest(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urlopen(profile_request, timeout=10) as result:
        return json.load(result)


def google_result(path: str):
    response = RedirectResponse(f"{APP_ORIGIN}{path}", headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        GOOGLE_COOKIE, path="/api/auth/google/callback",
        secure=SECURE_COOKIE, httponly=True, samesite="lax",
    )
    return response


@router.get("/google/callback")
def google_callback(request: Request, state: str = "", code: str = ""):
    expected, _, verifier = request.cookies.get(GOOGLE_COOKIE, "").partition(".")
    if not (code and state and state.isascii() and verifier and GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
        return google_result("/?auth=google-failed")
    if not secrets.compare_digest(state, expected):
        return google_result("/?auth=google-failed")
    try:
        profile = google_profile(code, verifier)
        subject = profile["sub"]
        email = profile["email"].strip().lower()
        if not subject or not email or profile.get("email_verified") is not True:
            return google_result("/?auth=google-failed")
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return google_result("/?auth=google-failed")

    try:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            user = db.execute("SELECT id FROM users WHERE google_sub = ?", (subject,)).fetchone()
            user_id = user["id"] if user else db.execute(
                "INSERT INTO users (email, google_sub) VALUES (?, ?)", (email, subject)
            ).lastrowid
    except sqlite3.IntegrityError:
        return google_result("/?auth=google-email-in-use")

    response = google_result("/dashboard")
    issue_session(request, response, user_id)
    return response
