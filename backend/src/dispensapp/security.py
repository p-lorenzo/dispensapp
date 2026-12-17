"""Password hashing (stdlib scrypt) and opaque token helpers."""

import hashlib
import hmac
import secrets
import threading

_N, _R, _P = 2**14, 8, 1
# Each verification needs 16 MB: a burst of logins must not exhaust a 1 GB board.
_verify_slots = threading.BoundedSemaphore(2)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "scrypt":
        return False
    with _verify_slots:
        candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(candidate.hex(), digest)


# Checked when the user does not exist, so response time does not reveal valid usernames.
UNKNOWN_USER_HASH = hash_password(secrets.token_urlsafe(16))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # Tokens are 256-bit random values, so a plain digest is enough.
    return hashlib.sha256(token.encode()).hexdigest()
