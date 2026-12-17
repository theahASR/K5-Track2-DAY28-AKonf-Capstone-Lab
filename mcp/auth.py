from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import HTTPException, Request

JWT_SECRET = os.getenv("JWT_SECRET", "")
ISSUER = "vin-day28"
ROLES = ("viewer", "analyst", "admin", "research")
ROLE_LEVEL = {"viewer": 0, "analyst": 1, "admin": 2}
TOOL_ROLES: dict[str, set[str]] = {
    "describe_dataset": {"viewer", "analyst", "admin", "research"},
    "read_crm": {"viewer", "analyst", "admin"},
    "read_erp": {"analyst", "admin"},
    "query_gold": {"viewer", "analyst", "admin"},
    "get_lineage": {"viewer", "analyst", "admin"},
    "search_documents": {"viewer", "analyst", "admin", "research"},
    "get_document": {"viewer", "analyst", "admin", "research"},
    "create_credit_request": {"analyst", "admin"},
}


@dataclass(frozen=True)
class Claims:
    sub: str
    role: str
    exp: int
    iat: int


def decode_token(token: str) -> Claims:
    if not JWT_SECRET:
        raise HTTPException(status_code=503, detail="JWT secret is not configured")
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["sub", "role", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="JWT expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid JWT") from exc
    if not isinstance(payload["sub"], str) or not payload["sub"] or payload["role"] not in ROLES:
        raise HTTPException(status_code=403, detail="Unknown subject or role")
    return Claims(sub=payload["sub"], role=payload["role"], exp=int(payload["exp"]), iat=int(payload["iat"]))


def issue_token(sub: str, role: str, ttl: int = 900) -> str:
    now = int(time.time())
    return jwt.encode({"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}, JWT_SECRET, algorithm="HS256")


def claims_from_request(request: Request) -> Claims:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    return decode_token(header.removeprefix("Bearer ").strip())


def authorize_tool(claims: Claims, tool: str) -> None:
    allowed = TOOL_ROLES.get(tool)
    if allowed is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool}")
    if claims.role not in allowed:
        raise HTTPException(status_code=403, detail=f"Role {claims.role} cannot call {tool}")


def allowed_document_roles(role: str) -> list[str]:
    if role == "research":
        return ["viewer"]
    level = ROLE_LEVEL.get(role)
    if level is None:
        return []
    return [name for name, rank in ROLE_LEVEL.items() if rank <= level]
