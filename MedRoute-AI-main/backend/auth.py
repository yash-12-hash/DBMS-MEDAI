"""Authentication, JWT management, token revocation, RBAC, and rate limiting."""
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from database import get_db
from models import iso

bearer = HTTPBearer(auto_error=False)


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:  # noqa: BLE001
        return False


def jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET is not configured")
    return secret


def create_access_token(user: dict) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "480")))
    jti = uuid.uuid4().hex
    payload = {
        "sub": user["user_id"],
        "role": user.get("role", "patient"),
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": expires,
    }
    token = jwt.encode(payload, jwt_secret(), algorithm="HS256")
    return token, jti, expires


def decode_token(token: str) -> dict:
    try:
        claims = jwt.decode(token, jwt_secret(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired session. Please sign in again.") from exc

    jti = claims.get("jti")
    if jti and get_db().revoked_tokens.find_one({"jti": jti}, {"_id": 1}):
        raise HTTPException(401, "Session has been signed out. Please sign in again.")
    return claims


def sanitize_user(user: dict) -> dict:
    return {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "patient"),
        "phone": user.get("phone"),
        "authorized_hospital_id": user.get("authorized_hospital_id"),
        "account_status": user.get("account_status", "active"),
        "route_history_consent": bool(user.get("route_history_consent", False)),
        "created_at": iso(user.get("created_at")),
        "updated_at": iso(user.get("updated_at")),
    }


def current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> dict:
    if creds is None:
        raise HTTPException(401, "Authentication required.", headers={"WWW-Authenticate": "Bearer"})
    claims = decode_token(creds.credentials)
    user = get_db().users.find_one({"user_id": claims.get("sub")}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(401, "Invalid or expired session. Please sign in again.")
    if user.get("account_status", "active") != "active":
        raise HTTPException(403, "This account is suspended. Contact an administrator.")
    user["_token_jti"] = claims.get("jti")
    user["_token_exp"] = claims.get("exp")
    return user


def optional_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> Optional[dict]:
    if creds is None:
        return None
    return current_user(creds)


def require_roles(*roles: str):
    def _guard(user: dict = Depends(current_user)) -> dict:
        if user.get("role") not in roles:
            raise HTTPException(403, "You do not have permission to perform this action.")
        return user

    return _guard


require_patient = require_roles("patient")
require_staff = require_roles("hospital_staff")
require_admin = require_roles("admin")


def revoke_token(jti: Optional[str], exp: Optional[int | float]) -> None:
    if not jti:
        return
    expires_at = (
        datetime.fromtimestamp(exp, tz=timezone.utc)
        if isinstance(exp, (int, float))
        else datetime.now(timezone.utc) + timedelta(hours=8)
    )
    get_db().revoked_tokens.update_one(
        {"jti": jti},
        {"$set": {"jti": jti, "expires_at": expires_at, "revoked_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


class SlidingWindowRateLimiter:
    """Lightweight per-IP sliding-window rate limiter for auth and routing endpoints."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, bucket: str, limit: int, window_seconds: int = 60) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[bucket]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, "Too many requests. Please wait a moment and try again.")
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def limit_auth(request: Request) -> None:
    limit = int(os.getenv("RATE_LIMIT_AUTH_PER_MIN", "30"))
    ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"auth:{ip}", limit, 60)


def limit_routes(request: Request) -> None:
    limit = int(os.getenv("RATE_LIMIT_ROUTE_PER_MIN", "60"))
    ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"routes:{ip}", limit, 60)
