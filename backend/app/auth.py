"""Passwords and tokens with nothing but the standard library.

Passwords are PBKDF2-HMAC-SHA256 with a per-user salt and a stored iteration
count, so a database leak does not hand over the passwords. Tokens are
HMAC-signed and expire; there is no session table to keep in sync.
"""
import base64
import hashlib
import hmac
import json
import os
import time

ITERATIONS = 260_000


def hash_password(password: str, *, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        # A legacy unsalted SHA-256 hash from the desktop app: accept it once,
        # the caller re-hashes on successful login.
        return hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(), stored)
    if scheme != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(user_id: str, username: str, role: str, secret: str, ttl_minutes: int) -> str:
    body = {"sub": user_id, "usr": username, "role": role, "exp": int(time.time()) + ttl_minutes * 60}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(token: str, secret: str) -> dict | None:
    try:
        payload, sig = token.split(".")
    except ValueError:
        return None
    expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        body = json.loads(_unb64(payload))
    except Exception:
        return None
    try:
        expires = int(body.get("exp", 0))
    except (TypeError, ValueError):
        return None                 # a token we did not mint: refuse, do not crash
    if expires < time.time():
        return None
    return body
