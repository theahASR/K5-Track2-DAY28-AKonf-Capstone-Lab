from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import HTTPException, Request

JWT_SECRET = os.getenv("JWT_SECRET", "")
ISSUER = "vin-day28"


@dataclass(frozen=True)
class User:
    sub: str
    role: str


def issue_token(sub: str, role: str, ttl: int = 3600) -> str:
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not configured")
    now = int(time.time())
    return jwt.encode({"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}, JWT_SECRET, algorithm="HS256")


def decode(token: str) -> User:
    if not JWT_SECRET:
        raise HTTPException(status_code=503, detail="JWT secret is not configured")
    try:
        claims: dict[str, Any] = jwt.decode(token, JWT_SECRET, algorithms=["HS256"], issuer=ISSUER, options={"require": ["sub", "role", "iat", "exp"]})
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc
    if not isinstance(claims["sub"], str) or not claims["sub"] or claims["role"] not in {"viewer", "analyst", "admin", "research"}:
        raise HTTPException(status_code=403, detail="Unknown role or subject")
    return User(claims["sub"], claims["role"])


def current_user(request: Request) -> User:
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    return decode(auth.removeprefix("Bearer ").strip())
