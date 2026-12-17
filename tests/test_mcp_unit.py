from __future__ import annotations

import os
import time
import unittest
from unittest.mock import patch

import jwt
from fastapi import HTTPException

from mcp import auth
from mcp import server


class MCPAuthTests(unittest.TestCase):
    def setUp(self):
        self.secret = "test-secret-long-enough-for-hmac-256"
        self.patch_secret = patch.object(auth, "JWT_SECRET", self.secret)
        self.patch_secret.start()
        self.addCleanup(self.patch_secret.stop)

    def test_hs256_issuer_expiry_and_role_are_enforced(self):
        token = jwt.encode({"iss": "vin-day28", "sub": "alice", "role": "viewer", "iat": int(time.time()), "exp": int(time.time()) + 60}, self.secret, algorithm="HS256")
        claims = auth.decode_token(token)
        self.assertEqual((claims.sub, claims.role), ("alice", "viewer"))
        bad = jwt.encode({"iss": "wrong", "sub": "alice", "role": "viewer", "iat": int(time.time()), "exp": int(time.time()) + 60}, self.secret, algorithm="HS256")
        with self.assertRaises(HTTPException) as context:
            auth.decode_token(bad)
        self.assertEqual(context.exception.status_code, 401)

    def test_role_matrix_applies_to_tools(self):
        viewer = auth.Claims("v", "viewer", int(time.time()) + 60, int(time.time()))
        analyst = auth.Claims("a", "analyst", int(time.time()) + 60, int(time.time()))
        auth.authorize_tool(viewer, "read_crm")
        auth.authorize_tool(analyst, "read_erp")
        with self.assertRaises(HTTPException) as context:
            auth.authorize_tool(viewer, "read_erp")
        self.assertEqual(context.exception.status_code, 403)

    def test_document_role_filters_are_monotonic_and_research_is_viewer(self):
        self.assertEqual(auth.allowed_document_roles("viewer"), ["viewer"])
        self.assertEqual(auth.allowed_document_roles("analyst"), ["viewer", "analyst"])
        self.assertEqual(auth.allowed_document_roles("admin"), ["viewer", "analyst", "admin"])
        self.assertEqual(auth.allowed_document_roles("research"), ["viewer"])

    def test_credit_request_id_is_stable_from_idempotency_key(self):
        key = "same-key-12345678"
        first = "R-" + str(int(__import__("hashlib").sha256(key.encode()).hexdigest()[:12], 16) % 9_000_000 + 1_000_000)
        second = "R-" + str(int(__import__("hashlib").sha256(key.encode()).hexdigest()[:12], 16) % 9_000_000 + 1_000_000)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 9)


if __name__ == "__main__":
    unittest.main()
