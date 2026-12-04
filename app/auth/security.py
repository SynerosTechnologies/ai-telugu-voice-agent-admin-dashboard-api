"""Password hashing, signed session tokens, and login rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque

# scrypt parameters (OWASP recommended minimum work factors, stdlib-only)
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted scrypt."""
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dig_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${dig_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    try:
        algo, n_s, r_s, p_s, salt_b64, dig_b64 = stored_hash.split("$")
        if algo != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dig_b64.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


def create_session_token(
    *,
    user_id: int,
    username: str,
    role: str,
    secret: str,
    ttl_minutes: int,
) -> str:
    """Create an HMAC-SHA256 signed session token."""
    now = int(time.time())
    payload = {
        "uid": user_id,
        "sub": username,
        "role": role,
        "iat": now,
        "exp": now + ttl_minutes * 60,
        "jti": secrets.token_hex(8),
    }
    raw = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = _b64url_encode(
        hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).digest()
    )
    return f"{raw}.{sig}"


def verify_session_token(token: str, secret: str) -> dict | None:
    """Verify signature and expiry of a session token; return payload or None."""
    if not token or "." not in token or not secret:
        return None
    try:
        raw, sig = token.split(".", 1)
        expected_sig = _b64url_encode(
            hmac.new(
                secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256
            ).digest()
        )
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(_b64url_decode(raw).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


class LoginRateLimiter:
    """Simple sliding-window rate limiter for failed login attempts per IP."""

    def __init__(self, *, max_attempts: int = 10, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        dq = self._failures[key]
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        return dq

    def is_blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return len(self._prune(key, now)) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._prune(key, now)
            dq.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
