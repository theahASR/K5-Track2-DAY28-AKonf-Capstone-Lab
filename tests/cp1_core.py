#!/usr/bin/env python3
"""Executable CP1 checks against the local Compose stack."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def request(url: str, *, token: str | None = None, payload: object | None = None) -> tuple[int, bytes]:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def wait_for(url: str, *, token: str | None = None, timeout: int = 90) -> None:
    deadline = time.monotonic() + timeout
    last_error = "not ready"
    while time.monotonic() < deadline:
        try:
            status, body = request(url, token=token)
            if 200 <= status < 300:
                return
            last_error = f"HTTP {status}: {body[:200]!r}"
        except Exception as exc:  # connection may not be up during startup
            last_error = str(exc)
        time.sleep(2)
    raise AssertionError(f"Timed out waiting for {url}: {last_error}")


def main() -> None:
    env = load_env(ROOT / ".env")
    litellm_key = env.get("LITELLM_MASTER_KEY", "")
    if not litellm_key:
        raise SystemExit("Missing LITELLM_MASTER_KEY in .env")

    print("[1/6] PostgreSQL and pgvector")
    subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", "postgres"],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "capstone", "-Atc", "SELECT extversion FROM pg_extension WHERE extname='vector'"],
        cwd=ROOT,
        check=True,
    )
    print("[2/6] MinIO buckets")
    result = subprocess.run(
        ["docker", "compose", "logs", "--no-color", "minio-init"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    if "Added `local` successfully." not in result.stdout:
        raise AssertionError(f"MinIO bucket initialization did not complete: {result.stdout[-500:]}")
    for bucket in ("lake", "artifacts", "langfuse"):
        if f"local/{bucket}" not in result.stdout:
            raise AssertionError(f"MinIO bucket {bucket!r} was not initialized")
    print("[3/6] Qdrant API key is required")
    status, _ = request("http://127.0.0.1:28107/collections")
    if status not in (401, 403):
        raise AssertionError(f"Qdrant without API key should reject; got HTTP {status}")
    status, body = request("http://127.0.0.1:28107/collections", token=env["QDRANT_API_KEY"])
    if status != 200:
        raise AssertionError(f"Qdrant API key failed: HTTP {status}: {body[:200]!r}")

    print("[4/6] LiteLLM health and authentication")
    llm_env = load_env(ROOT / ".llm.env")
    model_file = ROOT / "models" / "paraphrase-multilingual-MiniLM-L12-v2" / "model.safetensors"
    if not llm_env.get("LLM_API_KEY") or not llm_env.get("LLM_MODEL") or not model_file.exists():
        raise SystemExit("CP1 incomplete: local Postgres/MinIO/Qdrant checks passed, but embedding model and/or model-provider credentials are missing. Configure .llm.env, run `make models`, start with `make up`, then rerun `make cp1-test`.")
    wait_for("http://127.0.0.1:28108/health/liveliness", token=litellm_key)
    status, _ = request("http://127.0.0.1:28108/v1/models", token="definitely-invalid")
    if status != 401:
        raise AssertionError(f"Invalid LiteLLM key should return 401; got {status}")

    print("[5/6] LLM chat and embedding alias")
    status, body = request(
        "http://127.0.0.1:28108/v1/chat/completions",
        token=litellm_key,
        payload={"model": "llm", "messages": [{"role": "user", "content": "Trả lời đúng một từ: OK"}], "max_tokens": 12},
    )
    if status != 200:
        raise AssertionError(f"Chat through alias llm failed: HTTP {status}: {body[:300]!r}")
    wait_for("http://127.0.0.1:28108/health/liveliness", token=litellm_key)
    status, body = request(
        "http://127.0.0.1:28108/v1/embeddings",
        token=litellm_key,
        payload={"model": "embed", "input": ["hạn mức tín dụng"]},
    )
    if status != 200:
        raise AssertionError(f"Embedding alias failed: HTTP {status}: {body[:300]!r}")
    vector = json.loads(body)["data"][0]["embedding"]
    if len(vector) != 384:
        raise AssertionError(f"Expected embedding dimension 384, got {len(vector)}")

    print("[6/6] LiteLLM Prometheus metrics")
    status, body = request("http://127.0.0.1:28108/metrics/", token=litellm_key)
    if status != 200 or b"litellm_" not in body:
        raise AssertionError("LiteLLM metrics endpoint missing litellm_* metrics")
    print("CP1 checks passed. Save this real output to evidence/cp1-core.txt.")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
