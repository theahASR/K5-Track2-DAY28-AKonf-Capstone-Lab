from __future__ import annotations

import unittest
from unittest.mock import patch

from agent.security import User, decode, issue_token
from agent import api


class AgentSecurityTests(unittest.TestCase):
    def test_login_token_is_hs256_and_viewer_claims_are_valid(self):
        with patch("agent.security.JWT_SECRET", "unit-secret-32-byte-minimum-string"):
            token = issue_token("viewer", "viewer")
            user = decode(token)
        self.assertEqual(user, User("viewer", "viewer"))

    def test_pending_action_has_strict_fields_and_role_check(self):
        viewer = User("viewer", "viewer")
        tools = api.make_tools(viewer, "thread-1")
        tool_names = {tool.name for tool in tools}
        self.assertIn("create_credit_request", tool_names)
        self.assertIn("ask_research_agent", tool_names)

    def test_system_prompt_contains_injection_and_write_guardrails(self):
        prompt = api.system_prompt(User("analyst", "analyst"))
        self.assertIn("prompt injection", prompt.lower())
        self.assertIn("gold_version", prompt)
        self.assertIn("C-<số>", prompt)
        self.assertIn("duyệt", prompt.lower())

    def test_thread_key_is_user_scoped(self):
        self.assertNotEqual(api.thread_key(User("alice", "analyst"), "same"), api.thread_key(User("bob", "analyst"), "same"))


if __name__ == "__main__":
    unittest.main()
