from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable

import pyarrow.compute as pc
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response

from . import lineage, metrics, steps, storage
from .config import settings

app = FastAPI(title="Day 28 data pipeline", version="1.0.0")


class StepRequest(BaseModel):
    airflow_run_id: str = Field(default_factory=lambda: f"manual-{uuid.uuid4().hex}", min_length=1, max_length=256)


def require_token(authorization: str | None = Header(default=None)) -> None:
    if not settings.pipeline_token or authorization != f"Bearer {settings.pipeline_token}":
        raise HTTPException(status_code=401, detail="Invalid pipeline bearer token")


def register_step(step: str, function: Callable[[str], dict[str, Any]]) -> None:
    async def run(body: StepRequest, _: None = Depends(require_token)):
        started = time.monotonic()
        try:
            result = function(body.airflow_run_id)
            metrics.record(step, "ok")
            return result
        except ValueError as exc:
            metrics.record(step, "error")
            try:
                detail = json.loads(str(exc))
            except json.JSONDecodeError:
                detail = {"message": str(exc)}
            raise HTTPException(status_code=422, detail=detail) from exc
        except Exception as exc:
            metrics.record(step, "error")
            try:
                lineage.emit(step, "FAIL", body.airflow_run_id, details={"error": type(exc).__name__})
            except Exception:
                pass
            raise HTTPException(status_code=500, detail=f"{step} failed: {type(exc).__name__}: {exc}") from exc
        finally:
            metrics.STEP_SECONDS.labels(step=step).observe(time.monotonic() - started)
    run.__name__ = f"step_{step}"
    app.post(f"/steps/{step}")(run)


for _step in ("bronze", "silver", "contract", "gold", "publish", "docs_bronze", "docs_silver", "docs_contract", "docs_embed"):
    register_step(_step, getattr(steps, _step))


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics")
async def prometheus_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/publication")
async def publication(_: None = Depends(require_token)):
    return storage.read_json("manifests/latest.json", {"gold_version": None, "published_at": None})


@app.get("/facts/{account_id}")
async def fact(account_id: str, _: None = Depends(require_token)):
    try:
        table = storage.read_delta("gold/account_facts")
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Gold account facts are not available") from exc
    matches = table.filter(pc.equal(table["account_id"], account_id))
    if matches.num_rows == 0:
        raise HTTPException(status_code=404, detail="Account not found in published Gold")
    result = matches.to_pylist()[0]
    result["gold_version"] = storage.delta_version("gold/account_facts")
    return result


@app.get("/gold/region_summary")
async def region_summary(_: None = Depends(require_token)):
    try:
        table = storage.read_delta("gold/region_summary")
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Gold region summary is not available") from exc
    return {"gold_version": storage.delta_version("gold/region_summary"), "rows": table.to_pylist()}


@app.get("/tables")
async def tables(_: None = Depends(require_token)):
    names = ("bronze/cdc", "bronze/documents", "silver/accounts", "silver/orders", "silver/credit_requests", "silver/documents", "gold/account_facts", "gold/region_summary")
    result = {}
    for name in names:
        version = storage.delta_version(name)
        if version is None:
            result[name] = {"version": None, "rows": 0}
        else:
            result[name] = {"version": version, "rows": storage.read_delta(name).num_rows}
    return {"tables": result}


@app.get("/lineage/events")
async def lineage_events(limit: int = 50, _: None = Depends(require_token)):
    limit = max(1, min(limit, 500))
    results = []
    for key in reversed(sorted(storage.list_keys("lineage/"))):
        if key.endswith(".json"):
            event = storage.read_json(key)
            if event:
                results.append(event)
            if len(results) >= limit:
                break
    return {"events": results}
