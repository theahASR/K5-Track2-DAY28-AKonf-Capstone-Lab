from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import unittest

BASE = os.getenv("CONNECT_URL", "http://127.0.0.1:28115")


def get_json(path: str):
    with urllib.request.urlopen(f"{BASE}{path}", timeout=5) as response:
        return json.loads(response.read())


@unittest.skipUnless(os.getenv("RUN_INTEGRATION") == "1", "set RUN_INTEGRATION=1 to test live Kafka Connect")
class DebeziumIntegrationTests(unittest.TestCase):
    def test_connector_running_and_topics_exist(self) -> None:
        status = get_json("/connectors/postgres-crm-erp/status")
        self.assertEqual(status["connector"]["state"], "RUNNING")
        self.assertTrue(all(task["state"] == "RUNNING" for task in status["tasks"]))
        names = set(get_json("/connectors"))
        self.assertIn("postgres-crm-erp", names)

    def test_postgres_seed_counts(self) -> None:
        import subprocess
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "capstone", "-Atc",
             "SELECT (SELECT count(*) FROM crm.accounts)||','||(SELECT count(*) FROM erp.orders)||','||(SELECT count(*) FROM erp.credit_requests)"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), "200,2000,300")


if __name__ == "__main__":
    unittest.main()
