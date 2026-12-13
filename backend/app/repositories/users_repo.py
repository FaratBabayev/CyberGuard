"""SQL for users and sessions (D-16). Only password hashes and token hashes are stored."""
from datetime import datetime
from typing import List, Optional

import psycopg
from psycopg.rows import dict_row

USER_COLUMNS = "id, username, password_hash, role, is_active, created_at"


def insert_user(connection: psycopg.Connection, username: str, password_hash: str, role: str) -> int:
    row = connection.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) RETURNING id",
        (username, password_hash, role),
    ).fetchone()
    return int(row[0])


def get_by_username(connection: psycopg.Connection, username: str) -> Optional[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"SELECT {USER_COLUMNS} FROM users WHERE username = %s", (username,))
        return cursor.fetchone()


def list_users(connection: psycopg.Connection) -> List[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"SELECT {USER_COLUMNS} FROM users ORDER BY username")
        return cursor.fetchall()


def set_role(connection: psycopg.Connection, username: str, role: str) -> bool:
    row = connection.execute("UPDATE users SET role = %s WHERE username = %s RETURNING id",
                             (role, username)).fetchone()
    return row is not None


def set_active(connection: psycopg.Connection, username: str, active: bool) -> Optional[int]:
    row = connection.execute("UPDATE users SET is_active = %s WHERE username = %s RETURNING id",
                             (active, username)).fetchone()
    return int(row[0]) if row else None


def set_password_hash(connection: psycopg.Connection, username: str, password_hash: str) -> Optional[int]:
    row = connection.execute("UPDATE users SET password_hash = %s WHERE username = %s RETURNING id",
                             (password_hash, username)).fetchone()
    return int(row[0]) if row else None


# --- sessions ---

def insert_session(connection: psycopg.Connection, token_hash: str, user_id: int,
                   expires_at: datetime) -> None:
    connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
        (token_hash, user_id, expires_at),
    )


def session_user(connection: psycopg.Connection, token_hash: str) -> Optional[dict]:
    """The active user of a session that has not expired, or None."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT u.id, u.username, u.role FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now() AND u.is_active
            """,
            (token_hash,),
        )
        return cursor.fetchone()


def delete_session(connection: psycopg.Connection, token_hash: str) -> None:
    connection.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))


def delete_user_sessions(connection: psycopg.Connection, user_id: int) -> int:
    return connection.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,)).rowcount


def delete_expired_sessions(connection: psycopg.Connection) -> int:
    return connection.execute("DELETE FROM sessions WHERE expires_at <= now()").rowcount
