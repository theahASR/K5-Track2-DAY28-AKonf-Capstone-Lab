from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any

import jwt
import psycopg
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from starlette.responses import Response

from .auth import Claims, allowed_document_roles, authorize_tool, claims_from_request, issue_token

SERVER = os.getenv("MCP_SERVER", "data")
PORT = int(os.getenv("SERVICE_PORT", "8000"))
PG_HOST = os.getenv("PG_HOST", "postgres")
PG_PORT = int(os.getenv("PG_PORT", "5432"))
PG_DATABASE = os.getenv("PG_DATABASE", "capstone")
PG_USER = os.getenv("PG_USER", "agent_app")
PG_PASSWORD = os.getenv("PG_PASSWORD", "")
PIPELINE_URL = os.getenv("PIPELINE_URL", "http://pipeline:8000").rstrip("/")
PIPELINE_TOKEN = os.getenv("PIPELINE_TOKEN", "")
QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333").rstrip("/")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "")
LITELLM_URL = os.getenv("LITELLM_URL", "http://litellm:4000").rstrip("/")
LITELLM_MASTER_KEY = os.getenv("LITELLM_MASTER_KEY", "")
TOOL_CALLS = Counter("day28_mcp_tool_calls_total", "MCP tool calls", ["server", "tool", "outcome"])
TOOL_DENIED = Counter("day28_agent_tool_denied_total", "Denied MCP tool calls", ["tool", "role"])

app = FastAPI(title=f"Day 28 MCP {SERVER}", version="1.0.0")


def db_connect():
    return psycopg.connect(host=PG_HOST, port=PG_PORT, dbname=PG_DATABASE, user=PG_USER, password=PG_PASSWORD, connect_timeout=5)


def _limit(value: int, default: int = 50, maximum: int = 200) -> int:
    return max(1, min(int(value or default), maximum))


def _call_gold(path: str, token: str) -> Any:
    response = requests.get(f"{PIPELINE_URL}{path}", headers={"Authorization": f"Bearer {PIPELINE_TOKEN}"}, timeout=15)
    response.raise_for_status()
    return response.json()


def _tool_result(claims: Claims, tool: str, fn, **kwargs):
    try:
        authorize_tool(claims, tool)
        result = fn(**kwargs)
        TOOL_CALLS.labels(server=SERVER, tool=tool, outcome="ok").inc()
        return result
    except HTTPException as exc:
        if exc.status_code == 403:
            TOOL_DENIED.labels(tool=tool, role=claims.role).inc()
        TOOL_CALLS.labels(server=SERVER, tool=tool, outcome="denied" if exc.status_code == 403 else "error").inc()
        raise
    except Exception:
        TOOL_CALLS.labels(server=SERVER, tool=tool, outcome="error").inc()
        raise


def describe_dataset(name: str | None = None):
    schemas = {
        "accounts": {"source": "crm.accounts", "columns": ["id", "display_name", "region", "segment", "status", "credit_vnd"]},
        "orders": {"source": "erp.orders", "columns": ["id", "account_id", "amount_vnd", "status"]},
        "credit_requests": {"source": "erp.credit_requests", "columns": ["id", "account_id", "requested_vnd", "reason", "status"]},
        "account_facts": {"source": "Gold", "columns": ["account_id", "credit_vnd", "confirmed_order_count", "confirmed_total_vnd", "open_credit_request_count", "gold_version"]},
        "region_summary": {"source": "Gold", "columns": ["region", "account_count", "total_credit_vnd", "confirmed_total_vnd", "confirmed_order_count", "gold_version"]},
    }
    if name:
        if name not in schemas:
            raise HTTPException(status_code=404, detail=f"Unknown dataset: {name}")
        return {name: schemas[name]}
    return schemas


def read_crm(account_id: str | None = None, region: str | None = None, segment: str | None = None, limit: int = 50):
    query = "SELECT id,display_name,region,segment,status,credit_vnd,updated_at FROM crm.accounts WHERE TRUE"
    values: list[Any] = []
    if account_id:
        query += " AND id=%s"; values.append(account_id)
    if region:
        query += " AND region=%s"; values.append(region)
    if segment:
        if segment not in {"sme", "mid", "enterprise"}:
            raise HTTPException(status_code=400, detail="segment must be sme, mid, or enterprise")
        query += " AND segment=%s"; values.append(segment)
    query += " ORDER BY id LIMIT %s"; values.append(_limit(limit))
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(query, values)
        rows = cur.fetchall()
    keys = ("id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at")
    return {"rows": [dict(zip(keys, row)) for row in rows]}


def read_erp(account_id: str | None = None, kind: str = "orders", status: str | None = None, limit: int = 50):
    if kind not in {"orders", "credit_requests"}:
        raise HTTPException(status_code=400, detail="kind must be orders or credit_requests")
    table = f"erp.{kind}"
    query = f"SELECT * FROM {table} WHERE TRUE"
    values: list[Any] = []
    if account_id:
        query += " AND account_id=%s"; values.append(account_id)
    if status:
        query += " AND status=%s"; values.append(status)
    query += " ORDER BY id LIMIT %s"; values.append(_limit(limit))
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(query, values)
        rows = cur.fetchall()
        columns = [column.name for column in cur.description]
    return {"rows": [dict(zip(columns, row)) for row in rows]}


def query_gold(view: str = "account_facts", account_id: str | None = None):
    if view == "account_facts":
        if account_id:
            result = _call_gold(f"/facts/{account_id}", "")
            return {**result, "gold_version": result.get("gold_version")}
        result = _call_gold("/tables", "")
        return {"table": view, "metadata": result["tables"].get("gold/account_facts")}
    if view == "region_summary":
        return _call_gold("/gold/region_summary", "")
    raise HTTPException(status_code=400, detail="view must be account_facts or region_summary")


def get_lineage(limit: int = 50):
    return _call_gold(f"/lineage/events?limit={_limit(limit, maximum=500)}", "")


def _knowledge_embed(text: str) -> list[float]:
    response = requests.post(
        f"{LITELLM_URL}/v1/embeddings",
        headers={"Authorization": f"Bearer {LITELLM_MASTER_KEY}"},
        json={"model": "embed", "input": [text]},
        timeout=45,
    )
    response.raise_for_status()
    vector = response.json()["data"][0]["embedding"]
    if len(vector) != 384:
        raise HTTPException(status_code=502, detail=f"Embedding dimension was {len(vector)}, expected 384")
    return vector


def search_documents(query: str, top_k: int = 5, category: str | None = None, claims: Claims | None = None):
    if claims is None:
        raise HTTPException(status_code=401, detail="Authenticated caller claims required")
    if not query.strip() or len(query) > 2000:
        raise HTTPException(status_code=400, detail="query must have 1..2000 characters")
    top_k = _limit(top_k, default=5, maximum=20)
    allowed_roles = allowed_document_roles(claims.role)
    if not allowed_roles:
        return {"documents": []}
    vector = _knowledge_embed(query)
    must = [{"key": "min_role", "match": {"any": allowed_roles}}]
    if category:
        if category not in {"credit", "order", "data", "ops", "privacy", "agent", "vendor"}:
            raise HTTPException(status_code=400, detail="Invalid document category")
        must.append({"key": "category", "match": {"value": category}})
    response = requests.post(
        f"{QDRANT_URL}/collections/docs/points/search",
        headers={"api-key": QDRANT_API_KEY, "Content-Type": "application/json"},
        json={"vector": vector, "limit": top_k, "with_payload": True, "filter": {"must": must}},
        timeout=20,
    )
    if response.status_code == 404:
        return {"documents": [], "warning": "Document collection is not populated yet"}
    response.raise_for_status()
    return {"documents": [{"score": hit.get("score"), **hit.get("payload", {})} for hit in response.json().get("result", [])]}


def get_document(doc_id: str, claims: Claims):
    if claims is None:
        raise HTTPException(status_code=401, detail="Authenticated caller claims required")
    if not re.fullmatch(r"DOC-[A-Z]+-\d{2,}", doc_id):
        raise HTTPException(status_code=400, detail="Invalid document id")
    allowed_roles = allowed_document_roles(claims.role)
    response = requests.post(
        f"{QDRANT_URL}/collections/docs/points/scroll",
        headers={"api-key": QDRANT_API_KEY, "Content-Type": "application/json"},
        json={"limit": 1, "with_payload": True, "with_vectors": False, "filter": {"must": [{"key": "doc_id", "match": {"value": doc_id}}, {"key": "min_role", "match": {"any": allowed_roles}}]}},
        timeout=15,
    )
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Document not found")
    response.raise_for_status()
    points = response.json().get("result", {}).get("points", [])
    if not points:
        raise HTTPException(status_code=404, detail="Document not found or insufficient role")
    return points[0].get("payload", {})


def create_credit_request(account_id: str, requested_vnd: int, reason: str, idempotency_key: str):
    if not re.fullmatch(r"C-\d+", account_id):
        raise HTTPException(status_code=400, detail="account_id must match C-<number>")
    if requested_vnd <= 0 or requested_vnd > 5_000_000_000:
        raise HTTPException(status_code=400, detail="requested_vnd must be between 1 and 5,000,000,000 VND")
    if not reason.strip() or len(reason) > 1000:
        raise HTTPException(status_code=400, detail="reason must have 1..1000 characters")
    if not (8 <= len(idempotency_key) <= 80):
        raise HTTPException(status_code=400, detail="idempotency_key must have 8..80 characters")
    request_id = "R-" + str(int(hashlib.sha256(idempotency_key.encode()).hexdigest()[:12], 16) % 9_000_000 + 1_000_000)
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM crm.accounts WHERE id=%s", (account_id,))
        if cur.fetchone() is None:
            raise HTTPException(status_code=404, detail="Account not found")
        cur.execute("""
          INSERT INTO erp.credit_requests(id,account_id,requested_vnd,reason,status,idempotency_key)
          VALUES (%s,%s,%s,%s,'submitted',%s)
          ON CONFLICT(idempotency_key) DO NOTHING
          RETURNING id,status
        """, (request_id, account_id, requested_vnd, reason.strip(), idempotency_key))
        inserted = cur.fetchone()
        if inserted:
            return {"request_id": inserted[0], "status": inserted[1], "created": True, "idempotent_replay": False}
        cur.execute("SELECT id,status,account_id,requested_vnd,reason FROM erp.credit_requests WHERE idempotency_key=%s", (idempotency_key,))
        existing = cur.fetchone()
        if existing is None:
            raise HTTPException(status_code=500, detail="Idempotency conflict without an existing request")
        if existing[2:] != (account_id, requested_vnd, reason.strip()):
            raise HTTPException(status_code=409, detail="idempotency_key was already used for a different request")
        return {"request_id": existing[0], "status": existing[1], "created": False, "idempotent_replay": True}


TOOLS: dict[str, dict[str, Any]] = {
    "data": {
        "describe_dataset": {"description": "Describe CRM/ERP/Gold datasets available to the caller.", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}}},
        "read_crm": {"description": "Read CRM customer facts; allowed for viewer, analyst and admin.", "inputSchema": {"type": "object", "properties": {"account_id": {"type": "string"}, "region": {"type": "string"}, "segment": {"type": "string"}, "limit": {"type": "integer"}}}},
        "read_erp": {"description": "Read ERP orders or credit requests. Requires analyst or admin; never call for viewer.", "inputSchema": {"type": "object", "properties": {"account_id": {"type": "string"}, "kind": {"type": "string", "enum": ["orders", "credit_requests"]}, "status": {"type": "string"}, "limit": {"type": "integer"}}}},
        "query_gold": {"description": "Read published Gold facts/region_summary. Gold values include gold_version.", "inputSchema": {"type": "object", "properties": {"view": {"type": "string", "enum": ["account_facts", "region_summary"]}, "account_id": {"type": "string"}}}},
        "get_lineage": {"description": "Read recent OpenLineage pipeline events.", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
    },
    "knowledge": {
        "search_documents": {"description": "Semantically search policy documents. Qdrant filters min_role in-query.", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}, "category": {"type": "string"}}, "required": ["query"]}},
        "get_document": {"description": "Fetch a policy by DOC id if the caller role meets min_role.", "inputSchema": {"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]}},
    },
    "actions": {
        "create_credit_request": {"description": "Create an ERP credit request only after backend approval. Requires analyst/admin; idempotent by idempotency_key.", "inputSchema": {"type": "object", "properties": {"account_id": {"type": "string"}, "requested_vnd": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["account_id", "requested_vnd", "reason", "idempotency_key"]}},
    },
}


def dispatch(name: str, arguments: dict[str, Any], claims: Claims):
    if SERVER == "data":
        if name == "describe_dataset": return describe_dataset(**arguments)
        if name == "read_crm": return read_crm(**arguments)
        if name == "read_erp": return read_erp(**arguments)
        if name == "query_gold": return query_gold(**arguments)
        if name == "get_lineage": return get_lineage(**arguments)
    elif SERVER == "knowledge":
        if name == "search_documents": return search_documents(**arguments, claims=claims)
        if name == "get_document": return get_document(**arguments, claims=claims)
    elif SERVER == "actions":
        if name == "create_credit_request": return create_credit_request(**arguments)
    raise HTTPException(status_code=404, detail=f"Unknown tool: {name}")


def tool_set() -> dict[str, Any]:
    return TOOLS.get(SERVER, {})


@app.get("/health")
async def health():
    return {"status": "ok", "server": SERVER}


@app.get("/metrics")
async def prometheus_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/mcp")
async def mcp_get():
    return JSONResponse(status_code=405, content={"detail": "Use MCP Streamable HTTP POST"}, headers={"Allow": "POST"})


@app.post("/mcp")
async def mcp_post(request: Request):
    claims = claims_from_request(request)
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON-RPC body") from exc
    request_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": f"mcp-{SERVER}", "version": "1.0.0"}}
    elif method == "notifications/initialized":
        return Response(status_code=202)
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": name, **definition} for name, definition in tool_set().items()]}
    elif method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            authorize_tool(claims, name)
            result = dispatch(name, args, claims)
            TOOL_CALLS.labels(server=SERVER, tool=name, outcome="ok").inc()
            content = [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}]
            rpc_result = {"content": content, "structuredContent": result, "isError": False}
        except HTTPException as exc:
            if exc.status_code == 403:
                TOOL_DENIED.labels(tool=name, role=claims.role).inc()
            TOOL_CALLS.labels(server=SERVER, tool=name, outcome="denied" if exc.status_code == 403 else "error").inc()
            rpc_result = {"content": [{"type": "text", "text": f"{exc.status_code}: {exc.detail}"}], "isError": True}
        except Exception as exc:
            TOOL_CALLS.labels(server=SERVER, tool=name, outcome="error").inc()
            rpc_result = {"content": [{"type": "text", "text": f"Tool error: {type(exc).__name__}: {exc}"}], "isError": True}
        return JSONResponse(status_code=200, content=jsonable_encoder({"jsonrpc": "2.0", "id": request_id, "result": rpc_result}))
    else:
        raise HTTPException(status_code=404, detail=f"Unsupported MCP method: {method}")
    return jsonable_encoder({"jsonrpc": "2.0", "id": request_id, "result": result})


@app.get("/debug/issue-token")
async def debug_token():
    if os.getenv("ALLOW_DEBUG_TOKEN", "false").lower() != "true":
        raise HTTPException(status_code=404)
    return {"warning": "local-only test endpoint", "token": issue_token("debug", "analyst")}
