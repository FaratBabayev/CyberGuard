"""Who is calling, and may they do this? (D-16) These checks are the real ones; the frontend only
hides buttons a viewer cannot use.

    current_user     any signed-in user, else 401 UNAUTHENTICATED
    require_analyst  role analyst, else 403 FORBIDDEN

When PostgreSQL is down, the session cannot be checked: the answer is 503 DATABASE_UNAVAILABLE
(not 401), so the user is not sent to the sign-in page and the error-rate metric sees the outage.
"""
from fastapi import Depends, Request

from backend.app.auth import sessions
from backend.app.errors import ApiError
from backend.app.services.query_service import _database

ROLES = ("analyst", "viewer")


def current_user(request: Request) -> dict:
    token = request.cookies.get(sessions.COOKIE_NAME)
    if not token:
        raise ApiError(401, "UNAUTHENTICATED", "Sign in to use CyberGuard.")
    with _database(request.app.state.settings.database_url) as connection:
        user = sessions.lookup(connection, token)
    if user is None:
        raise ApiError(401, "UNAUTHENTICATED", "Your session has ended. Sign in again.")
    request.state.user = user  # for logging and audit columns
    return user


def require_analyst(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "analyst":
        raise ApiError(403, "FORBIDDEN",
                       "Your role (viewer) can only read data. Ask an analyst to make this change.")
    return user
