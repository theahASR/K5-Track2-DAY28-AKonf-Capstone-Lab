from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:28101"


def login(username: str, password: str) -> str:
    request = urllib.request.Request(BASE + "/auth/login", data=json.dumps({"username": username, "password": password}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())["access_token"]


def call(method: str, path: str, token: str | None = None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = raw.decode(errors="replace")
        return exc.code, result


@unittest.skipUnless(os.getenv("RUN_AGENT_INTEGRATION") == "1", "configure LiteLLM and sandbox, start agent-api, set RUN_AGENT_INTEGRATION=1")
class AgentIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        values = {}
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                values[key] = value
        cls.analyst = login("analyst", values["ANALYST_PASSWORD"])
        cls.viewer = login("viewer", values["VIEWER_PASSWORD"])

    def test_viewer_erp_denied_and_crm_allowed(self):
        status, _ = call("POST", "/tools/call", self.viewer, {"tool": "read_erp", "args": {"account_id": "C-1001"}})
        self.assertEqual(status, 403)
        status, response = call("POST", "/tools/call", self.viewer, {"tool": "read_crm", "args": {"account_id": "C-1001"}})
        self.assertEqual(status, 200, response)

    def test_hitl_approval_and_idempotency(self):
        thread = f"agent-hitl-{int(time.time())}"
        prompt = "Tạo yêu cầu nâng hạn mức 10000000 VND cho C-1001, lý do kiểm thử tích hợp"
        status, pending = call("POST", "/chat", self.analyst, {"message": prompt, "thread_id": thread})
        self.assertEqual(status, 200, pending)
        self.assertEqual(pending["status"], "approval_required")
        status, denied = call("POST", "/chat/resume", self.viewer, {"thread_id": thread, "approve": True})
        self.assertEqual(status, 403, denied)
        status, completed = call("POST", "/chat/resume", self.analyst, {"thread_id": thread, "approve": True})
        self.assertEqual(status, 200, completed)
        sql = "SELECT count(*) FROM erp.credit_requests WHERE account_id='C-1001' AND requested_vnd=10000000 AND reason='kiểm thử tích hợp'"
        result = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "capstone", "-Atc", sql], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
        self.assertEqual(int(result.stdout.strip()), 1)


if __name__ == "__main__":
    unittest.main()
