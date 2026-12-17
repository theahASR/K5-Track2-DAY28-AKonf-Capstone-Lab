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
BASE = os.getenv("PIPELINE_URL", "http://127.0.0.1:28116")


def env_values():
    result = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value
    return result


def call(method: str, path: str, token: str, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(f"{BASE}{path}", data=data, method=method, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            detail = json.loads(raw)
        except json.JSONDecodeError:
            detail = raw.decode(errors="replace")
        return exc.code, detail


@unittest.skipUnless(os.getenv("RUN_PIPELINE_INTEGRATION") == "1", "start pipeline/MinIO/Kafka and set RUN_PIPELINE_INTEGRATION=1")
class PipelineIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.token = env_values()["PIPELINE_TOKEN"]

    def step(self, name, run_id):
        status, result = call("POST", f"/steps/{name}", self.token, {"airflow_run_id": run_id})
        self.assertEqual(status, 200, result)
        return result

    def test_cdc_pipeline_publishes_gold_and_replay_is_idempotent(self):
        run_id = f"cp3-{int(time.time())}"
        self.step("docs_bronze", run_id)
        self.step("docs_silver", run_id)
        self.step("docs_contract", run_id)
        first = self.step("bronze", run_id)
        if first["changed"]:
            self.step("silver", run_id)
        contract = self.step("contract", run_id)
        self.assertTrue(contract["ok"])
        gold = self.step("gold", run_id)
        published = self.step("publish", run_id)
        self.assertEqual(gold["gold_version"], published["gold_version"])
        table_status, tables = call("GET", "/tables", self.token)
        self.assertEqual(table_status, 200)
        self.assertEqual(tables["tables"]["silver/accounts"]["rows"], 200)
        self.assertEqual(tables["tables"]["silver/documents"]["rows"], 40)
        second = self.step("bronze", run_id + "-replay")
        self.assertFalse(second["changed"])
        replay_total = self.step("silver", run_id + "-replay")["rows"]["accounts"]
        self.assertEqual(replay_total, 200)

    def test_contract_failure_quarantines_without_changing_gold(self):
        before_status, before = call("GET", "/publication", self.token)
        self.assertEqual(before_status, 200)
        bad_credit = "999999999"
        subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "capstone", "-c",
             f"ALTER TABLE crm.accounts DROP CONSTRAINT accounts_credit_ceiling; UPDATE crm.accounts SET credit_vnd={bad_credit} WHERE id='C-1001'"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
        )
        try:
            run_id = f"contract-fail-{int(time.time())}"
            self.step("bronze", run_id)
            self.step("silver", run_id)
            status, result = call("POST", "/steps/contract", self.token, {"airflow_run_id": run_id})
            self.assertEqual(status, 422, result)
            after_status, after = call("GET", "/publication", self.token)
            self.assertEqual(after_status, 200)
            self.assertEqual(before["gold_version"], after["gold_version"])
            check = subprocess.run(
                ["docker", "compose", "exec", "-T", "pipeline", "python", "-c",
                 f"from app import storage; assert storage.read_json('quarantine/contracts/{run_id}.json')['ok'] is False"],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            self.assertEqual(check.returncode, 0, check.stderr)
        finally:
            subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "capstone", "-c", "UPDATE crm.accounts SET credit_vnd=109000000 WHERE id='C-1001'; ALTER TABLE crm.accounts ADD CONSTRAINT accounts_credit_ceiling CHECK ((segment='sme' AND credit_vnd<=400000000) OR (segment='mid' AND credit_vnd<=2000000000) OR (segment='enterprise' AND credit_vnd<=10000000000))"], cwd=ROOT, encoding="utf-8", errors="replace", check=True)


if __name__ == "__main__":
    unittest.main()
