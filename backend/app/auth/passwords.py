"""Password hashing (stdlib hashlib.scrypt), policy checks, and email normalization."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import secrets

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

SCRYPT_N = 32768
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 64 * 1024 * 1024
_SALT_BYTES = 16
_SCHEME = "scrypt"


def normalize_email(raw: str) -> str:
    """Validate and canonicalize an email address to lowercase."""

    email = raw.strip().lower()
    if not email or len(email) > 320 or any(ch.isspace() for ch in email):
        raise ValueError("Please enter a valid email address.")
    if email.count("@") != 1:
        raise ValueError("Please enter a valid email address.")
    local, domain = email.split("@", 1)
    if (
        not local
        or not domain
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
        or ".." in domain
    ):
        raise ValueError("Please enter a valid email address.")
    return email


def validate_password(password: str) -> None:
    """Enforce NIST-aligned length bounds and non-blank password rules."""

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
        )
    if not password.strip():
        raise ValueError("Password cannot be blank.")


def _derive(password: str, salt: bytes, *, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=max(SCRYPT_MAXMEM, 128 * n * r * 2),
        dklen=dklen,
    )


def hash_password_sync(password: str) -> str:
    """Hash a password with scrypt into a self-describing versioned string."""

    salt = secrets.token_bytes(_SALT_BYTES)
    derived = _derive(
        password,
        salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(derived).decode("ascii")
    return f"{_SCHEME}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${dk_b64}"


_DUMMY_HASH = hash_password_sync("axiom-timing-equalizer-placeholder")


def verify_password_sync(password: str, stored_hash: str | None) -> bool:
    """Verify a password in constant time, running dummy scrypt when hash is absent."""

    if not stored_hash or len(password) > MAX_PASSWORD_LENGTH:
        _verify_parsed(password, _DUMMY_HASH)
        return False
    return _verify_parsed(password, stored_hash)


def _verify_parsed(password: str, stored_hash: str) -> bool:
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != _SCHEME:
        _verify_parsed(password, _DUMMY_HASH)
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = base64.b64decode(parts[4].encode("ascii"), validate=True)
        expected = base64.b64decode(parts[5].encode("ascii"), validate=True)
    except (ValueError, TypeError):
        return False
    if n <= 0 or r <= 0 or p <= 0 or not salt or not expected:
        return False
    try:
        actual = _derive(password, salt, n=n, r=r, p=p, dklen=len(expected))
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(hash_password_sync, password)


async def verify_password(password: str, stored_hash: str | None) -> bool:
    return await asyncio.to_thread(verify_password_sync, password, stored_hash)
