from __future__ import annotations

import json
import os
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTS = {"mcp-data": 28112, "mcp-knowledge": 28113, "mcp-actions": 28114}


def local_env():
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value
    return values


def issue(secret: str, sub: str, role: str) -> str:
    import jwt
    now = int(time.time())
    return jwt.encode({"iss": "vin-day28", "sub": sub, "role": role, "iat": now, "exp": now + 300}, secret, algorithm="HS256")


def call(port: int, token: str, method: str, params=None):
    payload = {"jsonrpc": "2.0", "id": "test-1", "method": method, "params": params or {}}
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/mcp",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


@unittest.skipUnless(os.getenv("RUN_MCP_INTEGRATION") == "1", "start MCP services and set RUN_MCP_INTEGRATION=1")
class MCPIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = local_env()
        cls.viewer = issue(cls.env["JWT_SECRET"], "viewer-user", "viewer")
        cls.analyst = issue(cls.env["JWT_SECRET"], "analyst-user", "analyst")

    def test_all_servers_return_tools_and_viewer_denied_directly(self):
        expected = {"mcp-data": {"read_crm", "read_erp"}, "mcp-actions": {"create_credit_request"}, "mcp-knowledge": {"search_documents", "get_document"}}
        for server, port in PORTS.items():
            status, response = call(port, self.analyst, "tools/list")
            self.assertEqual(status, 200, response)
            names = {tool["name"] for tool in response["result"]["tools"]}
            self.assertTrue(expected[server].issubset(names), (server, names))
        status, response = call(PORTS["mcp-data"], self.viewer, "tools/call", {"name": "read_erp", "arguments": {"account_id": "C-1001"}})
        self.assertEqual(status, 200)
        self.assertTrue(response["result"]["isError"])
        self.assertIn("403", response["result"]["content"][0]["text"])

    def test_create_credit_request_idempotency_key_creates_one_row(self):
        args = {"account_id": "C-1001", "requested_vnd": 10_000_000, "reason": "integration test", "idempotency_key": f"cp4-{int(time.time())}-unique"}
        first_status, first = call(PORTS["mcp-actions"], self.analyst, "tools/call", {"name": "create_credit_request", "arguments": args})
        second_status, second = call(PORTS["mcp-actions"], self.analyst, "tools/call", {"name": "create_credit_request", "arguments": args})
        self.assertEqual((first_status, second_status), (200, 200))
        first_result = first["result"]["structuredContent"]
        second_result = second["result"]["structuredContent"]
        self.assertEqual(first_result["request_id"], second_result["request_id"])
        self.assertTrue(second_result["idempotent_replay"])


if __name__ == "__main__":
    unittest.main()
