"""Security, CSRF, session flash, and redirect helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a plaintext password using memory-hard scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(digest).decode("ascii")
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    try:
        algo, n_str, r_str, p_str, salt_b64, expected_b64 = stored_hash.split("$", 5)
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(expected_b64.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def get_or_create_csrf_token(request: Request) -> str:
    """Return the session CSRF token, creating one lazily if absent."""
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def verify_csrf(request: Request, form_token: str | None = None) -> None:
    """Validate CSRF token submitted via form field or X-CSRF-Token header."""
    expected = request.session.get("csrf_token", "")
    supplied = form_token or request.headers.get("X-CSRF-Token", "")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        raise HTTPException(
            status_code=400,
            detail="Security token expired or missing. Please refresh the page and try again.",
        )


def add_flash(request: Request, message: str, category: str = "info") -> None:
    """Queue a one-time flash message stored inside the signed session cookie."""
    flashes = list(request.session.get("_flashes", []))
    flashes.append([category, message])
    request.session["_flashes"] = flashes


def pop_flashes(request: Request) -> list[tuple[str, str]]:
    """Retrieve and clear all queued flash messages for the current request."""
    raw = request.session.pop("_flashes", [])
    return [(item[0], item[1]) for item in raw if isinstance(item, list) and len(item) == 2]


def is_safe_redirect_url(target: str | None) -> bool:
    """Prevent open redirects by permitting only local relative URLs."""
    if not target:
        return False
    return target.startswith("/") and not target.startswith("//") and "\\" not in target
