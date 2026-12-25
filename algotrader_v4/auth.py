"""
auth.py — JWT app login + Kite OAuth helpers
"""
from __future__ import annotations

import hmac
import threading
import time

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt as pyjwt
from jwt.exceptions import InvalidTokenError

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer

import bcrypt as _bcrypt

from config import settings

_oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

ALGORITHM = "HS256"


# ── Password helpers ──────────────────────────────────────────────
# bcrypt is used directly (not through passlib): passlib 1.7 cannot read bcrypt ≥ 4.1's version
# and fails every login. Hashes are standard $2b$ strings, so anything passlib produced still works.

def hash_password(plain: str) -> str:
    return _bcrypt.hashpw(plain.encode("utf-8")[:72], _bcrypt.gensalt(rounds=12)).decode("ascii")

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False

_DUMMY_HASH = "$2b$12$C6UzMDM.H6dfI/f/IKcEeO7ZBpOTGQ1xU1pXqNiMC2ErHSJRzRr0a"     # no password; costs the same time


def same(a: str, b: str) -> bool:
    """Constant-time comparison; an empty expected value never matches."""
    return bool(b) and hmac.compare_digest((a or "").encode("utf-8"), b.encode("utf-8"))


def authenticate(username: str, password: str) -> bool:
    """Fail closed: an empty password never logs in, and with neither ADMIN_PASSWORD_HASH nor ADMIN_PASSWORD
    configured password login is disabled (use the API key)."""
    if not password:
        return False
    user_ok = same(username, settings.admin_username)
    if settings.admin_password_hash:         # a wrong username takes as long as a wrong password
        return verify_password(password, settings.admin_password_hash if user_ok else _DUMMY_HASH) and user_ok
    return same(password, settings.admin_password) and user_ok


# ── Login attempts ────────────────────────────────────────────────

class LoginGuard:
    """Wrong passwords per caller, and in total (many callers together), within WINDOW_S. A caller that has signed in
    since the start is not held back by the total, so strangers cannot lock the owner out."""
    WINDOW_S, PER_CALLER, TOTAL = 900.0, 8, 200

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fails: list[tuple[float, str]] = []
        self._known: set[str] = set()

    def start(self, caller: str) -> bool:
        """False: refuse without checking. Counts as a failure until success() takes it back, so parallel guesses
        cannot slip through."""
        now = time.monotonic()
        with self._lock:
            self._fails = [f for f in self._fails if now - f[0] < self.WINDOW_S]
            mine = sum(1 for _, c in self._fails if c == caller)
            if mine >= self.PER_CALLER or (len(self._fails) >= self.TOTAL and caller not in self._known):
                return False
            self._fails.append((now, caller))
            return True

    def success(self, caller: str) -> None:
        with self._lock:
            self._known.add(caller)
            self._fails = [f for f in self._fails if f[1] != caller]


login_guard = LoginGuard()


# ── JWT ───────────────────────────────────────────────────────────

def create_token(username: str) -> tuple[str, int]:
    """Returns (access_token, expires_in_seconds)."""
    expires = timedelta(hours=settings.jwt_expire_hours)
    expire_dt = datetime.now(timezone.utc) + expires
    token = pyjwt.encode(
        {"sub": username, "exp": expire_dt},
        settings.jwt_secret_key,
        algorithm=ALGORITHM,
    )
    return token, int(expires.total_seconds())

def decode_token(token: str) -> Optional[str]:
    """Returns username if token valid, else None."""
    try:
        payload = pyjwt.decode(token, settings.jwt_secret_key, algorithms=[ALGORITHM])
        return payload.get("sub")
    except InvalidTokenError:
        return None


# ── FastAPI dependency ────────────────────────────────────────────

async def current_user(token: str = Depends(_oauth2)) -> str:
    """Returns username; raises 401 if token invalid."""
    username = decode_token(token) if token else None
    if not username:
        raise HTTPException(status_code=401, detail="Invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"})
    return username

async def optional_user(token: str = Depends(_oauth2)) -> Optional[str]:
    """Returns username or None — never raises."""
    return decode_token(token) if token else None
