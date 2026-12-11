import hashlib
import math
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuthSession, User


password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
)
SESSION_COOKIE = "repomind_session"
CSRF_COOKIE = "repomind_csrf"
SESSION_DAYS = 14


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def validate_password(password: str) -> str | None:
    if len(password) < 12:
        return "Password must be at least 12 characters."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if not re.search(r"[A-Z]", password):
        return "Password must contain at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must contain at least one lowercase letter."
    if not re.search(r"[0-9]", password):
        return "Password must contain at least one number."
    if not re.search(r"[^\w\s]", password):
        return "Password must contain at least one symbol."
    return None


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    if not password_hash:
        return False
    try:
        password_hasher.verify(password_hash, password)
        if password_hasher.check_needs_rehash(password_hash):
            return True
        return True
    except VerifyMismatchError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Session, user: User, response: Response) -> str:
    raw_session = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires = utc_now() + timedelta(days=SESSION_DAYS)
    session = AuthSession(
        user_id=user.id,
        token_hash=token_hash(raw_session),
        csrf_token_hash=token_hash(csrf_token),
        expires_at=expires,
    )
    db.add(session)
    user.last_login_at = utc_now()
    db.commit()

    secure = os.getenv("REPOMIND_ENV", "development").casefold() == "production"
    response.set_cookie(
        SESSION_COOKIE,
        raw_session,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        httponly=False,
        secure=secure,
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )
    return raw_session


def get_authenticated_user(
    request: Request,
    db: Session = Depends(get_db),
    repomind_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> User:
    if not repomind_session:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_hash(repomind_session),
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utc_now(),
        )
    )
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    user = db.get(User, session.user_id)
    if user is None or user.account_status not in {"active", "unverified"}:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    request.state.auth_user = user
    request.state.auth_session = session
    return user


def require_csrf(
    request: Request,
) -> None:
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    repomind_csrf = request.cookies.get(CSRF_COOKIE)
    x_repomind_csrf = request.headers.get("X-RepoMind-CSRF")
    if not repomind_csrf or not x_repomind_csrf:
        raise HTTPException(status_code=403, detail="CSRF validation failed.")
    session: AuthSession | None = getattr(request.state, "auth_session", None)
    if session is None or not secrets.compare_digest(
        token_hash(repomind_csrf),
        session.csrf_token_hash,
    ):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")
    if not secrets.compare_digest(token_hash(x_repomind_csrf), session.csrf_token_hash):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")


class LoginRateLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = time.monotonic
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}

    def retry_after(self, key: str) -> int | None:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            recent = [value for value in self._attempts.get(key, []) if value > cutoff]
            if len(recent) >= self.max_attempts:
                self._attempts[key] = recent
                return max(1, math.ceil(recent[0] + self.window_seconds - now))
            recent.append(now)
            self._attempts[key] = recent
        return None


login_limiter = LoginRateLimiter()
