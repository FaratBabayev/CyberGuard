"""Password hashing with scrypt from the standard library (no extra package).

Stored format:  scrypt$<n>$<r>$<p>$<salt base64>$<hash base64>
The salt is random for every hash, so two users with the same password get different hashes.
Passwords are never logged, stored or returned.
"""
import base64
import hashlib
import hmac
import secrets

SCRYPT_N = 2 ** 14   # CPU/memory cost: about 16 MB and a few tens of milliseconds per hash
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256  # long enough for passphrases, short enough to stop huge inputs
PREFIX = "scrypt"


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=64 * 1024 * 1024, dklen=KEY_BYTES)


def hash_password(password: str) -> str:
    """Return the stored form of a new password."""
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return "$".join([PREFIX, str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P),
                     base64.b64encode(salt).decode("ascii"), base64.b64encode(key).decode("ascii")])


def verify_password(password: str, stored: str) -> bool:
    """True if the password matches the stored hash. Never raises on a malformed hash."""
    try:
        prefix, n, r, p, salt_b64, key_b64 = stored.split("$")
        if prefix != PREFIX:
            return False
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(key_b64, validate=True)
        actual = _derive(password, salt, int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)  # constant-time comparison


# Used when the username does not exist, so a wrong username takes as long as a wrong password
# (an attacker cannot find valid usernames by timing the answer).
_DUMMY_HASH = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    verify_password(password, _DUMMY_HASH)


def password_problem(password: str, username: str) -> str:
    """Why a new password is not acceptable, or "" if it is."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"The password must have at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"The password must have at most {MAX_PASSWORD_LENGTH} characters."
    if password.strip().lower() == username.strip().lower():
        return "The password must not be the same as the username."
    return ""
