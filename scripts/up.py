#!/usr/bin/env python3
"""Idempotently start the selected Compose profile and wait for health."""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, text=True, check=check)


def load_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


def main() -> None:
    if shutil.which("docker") is None:
        raise SystemExit("Docker CLI not found")
    if not (ROOT / ".env").exists():
        raise SystemExit("Missing .env. Run `make init-env` first.")

    validation = run("docker", "compose", "config", "--quiet", check=False)
    if validation.returncode:
        raise SystemExit(validation.returncode)

    run("docker", "compose", "run", "--rm", "data-loader")
    run("docker", "compose", "up", "-d", "postgres", "minio", "minio-init", "qdrant", "kafka", "connect", "register-cdc", "pipeline", "mcp-data", "mcp-knowledge", "mcp-actions", "research-agent")
    run(sys.executable, "scripts/apply_migrations.py")
    model_path = ROOT / "models" / "paraphrase-multilingual-MiniLM-L12-v2" / "model.safetensors"
    if model_path.exists():
        run("docker", "compose", "up", "-d", "vllm-embedding")
        llm = load_values(ROOT / ".llm.env")
        if llm.get("LLM_API_KEY") and llm.get("LLM_MODEL"):
            run("docker", "compose", "up", "-d", "litellm")
        else:
            print("LLM_API_KEY/LLM_MODEL are unset in .llm.env; LiteLLM will not be started.")
    else:
        print("Embedding model is not present; core data services started. Run `make models`, then `make up`.")

    deadline = time.monotonic() + 1200
    required = {"postgres", "minio", "qdrant", "kafka", "connect", "pipeline", "mcp-data", "mcp-knowledge", "mcp-actions", "research-agent"}
    if model_path.exists():
        required.add("vllm-embedding")
        llm = load_values(ROOT / ".llm.env")
        if llm.get("LLM_API_KEY") and llm.get("LLM_MODEL"):
            required.add("litellm")
    while time.monotonic() < deadline:
        inspect = subprocess.run(
            ["docker", "compose", "ps", "--status", "running", "--services"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        if inspect.returncode == 0 and required.issubset(inspect.stdout.splitlines()):
            print("Core services are running. Use `make cp1-test` to verify CP1 and `make verify` for deeper checks.")
            return
        time.sleep(5)
    run("docker", "compose", "ps", check=False)
    raise SystemExit("Timed out waiting for core services. Inspect `docker compose logs`.")


if __name__ == "__main__":
    main()
