from __future__ import annotations

import os
import re
from typing import Any

import requests
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, field_validator

SANDBOX_URL = os.getenv("SANDBOX_URL", "http://sandbox-runner:8000").rstrip("/")
SANDBOX_TOKEN = os.getenv("SANDBOX_TOKEN", "")


class PythonArgs(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000, description="Python code to execute in a network-isolated sandbox")

    @field_validator("code")
    @classmethod
    def nonempty_code(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("code must not be blank")
        return value


def run_python(code: str) -> dict[str, Any]:
    if not SANDBOX_TOKEN:
        return {"error": "Sandbox is unavailable: SANDBOX_TOKEN is not configured"}
    response = requests.post(f"{SANDBOX_URL}/run", headers={"Authorization": f"Bearer {SANDBOX_TOKEN}"}, json={"code": code}, timeout=20)
    response.raise_for_status()
    return response.json()


def make_sandbox_tool():
    return StructuredTool.from_function(
        func=run_python,
        name="run_python",
        description="Run a bounded Python calculation in an isolated sandbox. Network and filesystem access are denied; report failures truthfully.",
        args_schema=PythonArgs,
    )
