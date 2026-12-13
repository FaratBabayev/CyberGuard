"""Sign-in endpoints (D-16): POST /api/v1/auth/login, POST /api/v1/auth/logout, GET /api/v1/auth/me.

The session token travels only in an HttpOnly, SameSite=Strict cookie, so JavaScript never sees
it (FR-29). A wrong username and a wrong password give the same answer. Passwords are never logged.
"""
import logging
import re

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from backend.app.auth import passwords, sessions
from backend.app.auth.dependencies import current_user
from backend.app.errors import ApiError
from backend.app.repositories import users_repo
from backend.app.responses import success_response
from backend.app.services.query_service import _database

logger = logging.getLogger("cyberguard.auth")
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_SAFE_USERNAME = re.compile(r"^[a-z0-9_.-]{1,32}$")


class LoginBody(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=passwords.MAX_PASSWORD_LENGTH)


def _log_name(username: str) -> str:
    """Usernames come from the request; log them only if they look like a username (no log injection)."""
    return username if _SAFE_USERNAME.match(username) else "<invalid username>"


def _user_json(user: dict) -> dict:
    return {"username": user["username"], "role": user["role"]}


@router.post("/login")
def login(request: Request, body: LoginBody):
    settings = request.app.state.settings
    limiter = request.app.state.login_limiter
    username = body.username.strip().lower()
    client_ip = request.client.host if request.client else "unknown"

    if limiter.blocked(username, client_ip):
        logger.warning("Sign-in blocked for %s: too many failed attempts", _log_name(username))
        raise ApiError(429, "TOO_MANY_ATTEMPTS",
                       "Too many failed sign-in attempts. Wait 15 minutes and try again.")

    with _database(settings.database_url) as connection:
        user = users_repo.get_by_username(connection, username)
        if user is None or not user["is_active"]:
            passwords.dummy_verify(body.password)  # same timing as a wrong password
            ok = False
        else:
            ok = passwords.verify_password(body.password, user["password_hash"])
        token = sessions.create_session(connection, user["id"], settings.session_hours) if ok else None

    if not ok:
        limiter.record_failure(username, client_ip)
        logger.warning("Sign-in failed for %s", _log_name(username))
        raise ApiError(401, "INVALID_CREDENTIALS", "The username or password is wrong.")

    limiter.reset(username, client_ip)
    logger.info("Sign-in succeeded for %s (%s)", user["username"], user["role"])
    response = success_response(_user_json(user), "Signed in.")
    response.set_cookie(sessions.COOKIE_NAME, token, max_age=settings.session_hours * 3600,
                        path="/", httponly=True, samesite="strict", secure=settings.cookie_secure)
    return response


@router.post("/logout")
def logout(request: Request):
    """Ends the session on the server and removes the cookie. Safe to call when not signed in."""
    token = request.cookies.get(sessions.COOKIE_NAME)
    if token:
        with _database(request.app.state.settings.database_url) as connection:
            user = sessions.lookup(connection, token)
            sessions.end_session(connection, token)
        if user:
            logger.info("Signed out: %s", user["username"])
    response = success_response(None, "Signed out.")
    response.delete_cookie(sessions.COOKIE_NAME, path="/", httponly=True, samesite="strict",
                           secure=request.app.state.settings.cookie_secure)
    return response


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return success_response(_user_json(user), "Signed in.")
