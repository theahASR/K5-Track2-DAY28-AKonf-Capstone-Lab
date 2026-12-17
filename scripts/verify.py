#!/usr/bin/env python3
"""Verify compose/config and available checkpoint services without requiring LLM."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def parse_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    return values


def get(url: str, token: str | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, response.read()


def main() -> int:
    checks = []
    config = subprocess.run(["docker", "compose", "config", "--quiet"], cwd=ROOT, check=False)
    checks.append(("compose-config", config.returncode == 0))
    env = parse_env(ROOT / ".env")
    try:
        status, _ = get("http://127.0.0.1:28116/health")
        checks.append(("pipeline-health", status == 200))
        try:
            get("http://127.0.0.1:28116/publication")
            unauthorized = False
        except urllib.error.HTTPError as exc:
            unauthorized = exc.code == 401
        checks.append(("pipeline-auth-required", unauthorized))
    except Exception:
        checks.append(("pipeline-health", False))
    try:
        status, body = get("http://127.0.0.1:28115/connectors")
        connectors = json.loads(body)
        checks.append(("connect-health", status == 200 and "postgres-crm-erp" in connectors))
    except Exception:
        checks.append(("connect-health", False))
    for port, name in ((28112, "mcp-data"), (28113, "mcp-knowledge"), (28114, "mcp-actions"), (28111, "research-agent")):
        try:
            status, _ = get(f"http://127.0.0.1:{port}/health")
            checks.append((f"{name}-health", status == 200))
        except Exception:
            checks.append((f"{name}-health", False))
    for name, passed in checks:
        print(f"{'PASS' if passed else 'FAIL'} {name}")
    print(f"{sum(ok for _, ok in checks)}/{len(checks)} checks passed")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
