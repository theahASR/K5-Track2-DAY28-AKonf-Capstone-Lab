#!/usr/bin/env python3
"""Create local-only environment files without overwriting existing secrets."""
from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
LLM_FILE = ROOT / ".llm.env"
SECRET_NAMES = (
    "PG_ADMIN_PASSWORD",
    "CDC_PASSWORD",
    "INGEST_DB_PASSWORD",
    "APP_DB_PASSWORD",
    "AIRFLOW_DB_PASSWORD",
    "LITELLM_DB_PASSWORD",
    "LANGFUSE_DB_PASSWORD",
    "AGENT_DB_PASSWORD",
    "AIRFLOW_WEBSERVER_SECRET",
    "AIRFLOW_ADMIN_PASSWORD",
    "MINIO_ROOT_PASSWORD",
    "QDRANT_API_KEY",
    "LITELLM_MASTER_KEY",
    "JWT_SECRET",
    "PIPELINE_TOKEN",
    "SANDBOX_TOKEN",
    "A2A_TOKEN",
    "ANALYST_PASSWORD",
    "VIEWER_PASSWORD",
    "AIRFLOW_FERNET_KEY",
)


def write_private(path: Path, content: str) -> None:
    """Create a file exclusively; never replace user-provided credentials."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"Kept existing {path.name}; it was not overwritten.")
        return
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    if os.name != "nt":
        path.chmod(0o600)
    print(f"Created {path.name}. Review it locally; do not commit it.")


def main() -> None:
    env = "# Generated locally by make init-env. Never commit this file.\n"
    env += "\n".join(f"{name}={secrets.token_urlsafe(32)}" for name in SECRET_NAMES if name != "AIRFLOW_FERNET_KEY")
    env += f"\nAIRFLOW_FERNET_KEY={base64.urlsafe_b64encode(secrets.token_bytes(32)).decode('ascii')}"
    env += "\nLANGFUSE_PUBLIC_KEY=\nLANGFUSE_SECRET_KEY=\n"
    write_private(ENV_FILE, env)

    llm = (
        "# Add your provider key and model locally. Do not commit this file.\n"
        "# LLM_MODEL examples: openai/gpt-4o-mini, openrouter/anthropic/claude-3.5-haiku\n"
        "# LLM_API_BASE is optional; set it for OpenAI-compatible providers.\n"
        "LLM_API_KEY=\nLLM_MODEL=\nLLM_API_BASE=\n"
    )
    write_private(LLM_FILE, llm)


if __name__ == "__main__":
    main()
