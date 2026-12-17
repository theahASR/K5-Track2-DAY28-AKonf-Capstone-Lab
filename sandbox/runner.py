from __future__ import annotations

import hmac
import os
import platform
import time
import uuid
from typing import Any

import docker
from docker.errors import APIError, DockerException, NotFound
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from starlette.responses import Response

TOKEN = os.getenv("SANDBOX_TOKEN", "")
IMAGE = os.getenv("SANDBOX_IMAGE", "python:3.12-slim")
TIMEOUT = int(os.getenv("SANDBOX_TIMEOUT", "10"))
MEMORY = os.getenv("SANDBOX_MEMORY", "128m")
CPUS = float(os.getenv("SANDBOX_CPUS", "0.5"))
PIDS = int(os.getenv("SANDBOX_PIDS", "64"))
MAX_OUTPUT = 4000
RUNS = Counter("day28_sandbox_runs_total", "Sandbox executions", ["outcome"])

app = FastAPI(title="Day 28 isolated Python sandbox", version="1.0.0")
client = None


class RunBody(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000)

    @field_validator("code")
    @classmethod
    def code_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("code must not be blank")
        return value


def authorize(value: str | None) -> None:
    expected = f"Bearer {TOKEN}"
    if not TOKEN or not value or not hmac.compare_digest(value.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid sandbox bearer token")


def _docker() -> docker.DockerClient:
    global client
    if client is None:
        client = docker.from_env()
    return client


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/probe")
async def probe(authorization: str | None = Header(default=None)):
    authorize(authorization)
    runtime = "unknown"
    try:
        info = _docker().info()
        runtime = info.get("DefaultRuntime", "runc")
    except Exception:
        pass
    return {"kernel": platform.system(), "runtime": runtime}


@app.post("/run")
async def run(body: RunBody, authorization: str | None = Header(default=None)):
    authorize(authorization)
    engine = _docker()
    name = f"day28-sandbox-{uuid.uuid4().hex}"
    kwargs: dict[str, Any] = {
        "image": IMAGE,
        "command": ["python", "-I", "-c", body.code],
        "name": name,
        "detach": True,
        "network_mode": "none",
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "user": "65534:65534",
        "pids_limit": PIDS,
        "mem_limit": MEMORY,
        "memswap_limit": MEMORY,
        "nano_cpus": int(CPUS * 1_000_000_000),
        "tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
        "working_dir": "/tmp",
        "labels": {"com.vin.day28.sandbox": "true"},
        "auto_remove": False,
    }
    # Only use runsc when the Docker daemon explicitly has it installed.
    try:
        runtimes = engine.info().get("Runtimes", {})
        if "runsc" in runtimes:
            kwargs["runtime"] = "runsc"
    except Exception:
        pass

    container = None
    started = time.monotonic()
    timed_out = False
    oom_killed = False
    exit_code = 125
    stdout = ""
    stderr = ""
    runtime = kwargs.get("runtime", "runc")
    try:
        container = engine.containers.create(**kwargs)
        container.start()
        try:
            result = container.wait(timeout=TIMEOUT)
        except Exception as exc:
            if "timed out" in str(exc).lower() or isinstance(exc, TimeoutError):
                timed_out = True
                container.kill()
                result = container.wait(timeout=5)
            else:
                raise
        exit_code = int(result.get("StatusCode", 125))
        stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")[:MAX_OUTPUT]
        stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")[:2000]
        state = container.attrs.get("State", {})
        oom_killed = bool(state.get("OOMKilled", False))
        outcome = "timeout" if timed_out else "ok" if exit_code == 0 else "error"
        RUNS.labels(outcome=outcome).inc()
        return {"exit_code": 137 if timed_out else exit_code, "timed_out": timed_out, "stdout": stdout, "stderr": stderr, "oom_killed": oom_killed, "runtime": runtime, "seconds": round(time.monotonic() - started, 3)}
    except (DockerException, APIError) as exc:
        RUNS.labels(outcome="error").inc()
        raise HTTPException(status_code=502, detail=f"Sandbox execution failed: {type(exc).__name__}: {str(exc)[:300]}") from exc
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except NotFound:
                pass
            except Exception:
                pass
