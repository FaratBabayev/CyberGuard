"""scripts/manage_users.py: users are created with typed-in passwords only (D-16)."""
import importlib.util
import io
import sys
from pathlib import Path

import pytest

from backend.app.auth import passwords, sessions
from backend.app.db import connect
from backend.app.repositories import users_repo
from database.init_db import apply_schema

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "a-long-test-passphrase"  # test value only


def load_script():
    spec = importlib.util.spec_from_file_location("manage_users", ROOT / "scripts" / "manage_users.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["manage_users"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def typed(*answers):
    """Stands in for getpass: returns the answers in order."""
    queue = list(answers)
    return lambda prompt: queue.pop(0)


def run(db_url, argv, *answers):
    script, out = load_script(), io.StringIO()
    code = script.run(argv, db_url, ask=typed(*answers), out=out)
    return code, out.getvalue()


def test_create_stores_a_hash_and_never_prints_the_password(db_url):
    code, output = run(db_url, ["create", "--username", "Alice", "--role", "analyst"], PASSWORD, PASSWORD)
    assert code == 0 and "created with role analyst" in output
    assert PASSWORD not in output
    with connect(db_url) as connection:
        user = users_repo.get_by_username(connection, "alice")  # stored in lower case
    assert user["role"] == "analyst" and PASSWORD not in user["password_hash"]
    assert passwords.verify_password(PASSWORD, user["password_hash"])


def test_password_is_not_an_argument():
    script = load_script()
    with pytest.raises(SystemExit):
        script.build_parser().parse_args(["create", "--username", "bob", "--role", "viewer",
                                          "--password", PASSWORD])


@pytest.mark.parametrize("answers, message", [
    ((PASSWORD, PASSWORD + "x"), "not the same"),
    (("short", "short"), "at least 12"),
    (("bob-is-my-name", "bob-is-my-name"), None),
])
def test_bad_passwords_are_refused(db_url, answers, message):
    script = load_script()
    if message is None:  # a valid password, for contrast
        assert run(db_url, ["create", "--username", "bob", "--role", "viewer"], *answers)[0] == 0
        return
    with pytest.raises(script.CommandError, match=message):
        script.run(["create", "--username", "bob", "--role", "viewer"], db_url, ask=typed(*answers),
                   out=io.StringIO())
    with connect(db_url) as connection:
        assert users_repo.get_by_username(connection, "bob") is None


def test_duplicate_username_gives_a_clear_error(db_url):
    run(db_url, ["create", "--username", "bob", "--role", "viewer"], PASSWORD, PASSWORD)
    script = load_script()
    with pytest.raises(script.CommandError, match="already exists"):
        script.run(["create", "--username", "bob", "--role", "analyst"], db_url, ask=typed(), out=io.StringIO())


@pytest.mark.parametrize("bad", ["ab", "has space", "x" * 40, "semi;colon"])
def test_invalid_usernames_are_refused(bad):
    with pytest.raises(SystemExit):
        load_script().build_parser().parse_args(["create", "--username", bad, "--role", "viewer"])


def test_unknown_role_is_refused():
    with pytest.raises(SystemExit):
        load_script().build_parser().parse_args(["create", "--username", "bob", "--role", "admin"])


def test_disable_ends_sessions_and_enable_restores_sign_in(db_url):
    run(db_url, ["create", "--username", "bob", "--role", "viewer"], PASSWORD, PASSWORD)
    with connect(db_url) as connection:
        token = sessions.create_session(connection, users_repo.get_by_username(connection, "bob")["id"], 8)
    code, output = run(db_url, ["disable", "--username", "bob"])
    assert code == 0 and "1 session(s) ended" in output
    with connect(db_url) as connection:
        assert sessions.lookup(connection, token) is None
        assert users_repo.get_by_username(connection, "bob")["is_active"] is False
    run(db_url, ["enable", "--username", "bob"])
    with connect(db_url) as connection:
        assert users_repo.get_by_username(connection, "bob")["is_active"] is True


def test_set_role_list_and_reset_password(db_url):
    run(db_url, ["create", "--username", "bob", "--role", "viewer"], PASSWORD, PASSWORD)
    run(db_url, ["set-role", "--username", "bob", "--role", "analyst"])
    _, listing = run(db_url, ["list"])
    assert "bob" in listing and "analyst" in listing and "scrypt" not in listing

    new_password = "another-long-passphrase"
    run(db_url, ["reset-password", "--username", "bob"], new_password, new_password)
    with connect(db_url) as connection:
        stored = users_repo.get_by_username(connection, "bob")["password_hash"]
    assert passwords.verify_password(new_password, stored)
    assert not passwords.verify_password(PASSWORD, stored)


def test_unknown_user_gives_a_clear_error(db_url):
    script = load_script()
    for argv in (["disable", "--username", "ghost"], ["set-role", "--username", "ghost", "--role", "viewer"]):
        with pytest.raises(script.CommandError, match="does not exist"):
            script.run(argv, db_url, ask=typed(), out=io.StringIO())
