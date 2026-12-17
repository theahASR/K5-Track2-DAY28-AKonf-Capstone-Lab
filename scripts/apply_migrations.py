#!/usr/bin/env python3
"""Apply idempotent SQL migrations to the capstone database."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "postgres" / "migrations"


def main() -> int:
    files = sorted(MIGRATIONS.glob("*.sql"))
    for migration in files:
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "capstone"],
            cwd=ROOT,
            input=migration.read_text(encoding="utf-8"),
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            raise SystemExit(result.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
