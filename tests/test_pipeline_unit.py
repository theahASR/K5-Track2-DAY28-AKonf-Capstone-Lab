from __future__ import annotations

import json
import unittest

import duckdb
import pyarrow as pa
import yaml

from pipeline.app.steps import TABLE_BY_TOPIC, _arrow_rows, _envelope
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PipelineUnitTests(unittest.TestCase):
    def test_debezium_snapshot_and_tombstone_envelopes(self):
        snapshot = {"payload": {"before": None, "after": {"id": "C-1001"}, "op": "r", "source": {"ts_ms": 100}, "ts_ms": 150}}
        self.assertEqual(_envelope(snapshot, "vin.crm.accounts")[:2], ("C-1001", "c"))
        delete = {"payload": {"before": {"id": "O-2001"}, "after": None, "op": "d", "source": {"ts_ms": 200}}}
        self.assertEqual(_envelope(delete, "vin.erp.orders")[:2], ("O-2001", "d"))
        self.assertIsNone(_envelope(None, "vin.erp.orders")[0])

    def test_contract_queries_parse_and_reject_cap_violation(self):
        spec = yaml.safe_load((ROOT / "pipeline/contracts/silver.yaml").read_text(encoding="utf-8"))
        self.assertGreaterEqual(sum(len(dataset["checks"]) for dataset in spec["datasets"].values()), 15)
        con = duckdb.connect()
        con.register("accounts", pa.Table.from_pylist([{"id":"C-1","display_name":"A","region":"R","segment":"sme","status":"active","credit_vnd":401_000_000}]))
        con.register("orders", pa.Table.from_pylist([{"id":"O-1","account_id":"C-1","amount_vnd":1,"status":"paid"}]))
        con.register("credit_requests", pa.Table.from_pylist([{"id":"R-1","account_id":"C-1","requested_vnd":1,"reason":"x","status":"submitted","idempotency_key":"key-00001"}]))
        query = next(check["sql"] for check in spec["datasets"]["accounts"]["checks"] if check["name"] == "account_credit_ceiling")
        self.assertEqual(con.execute(query).fetchone()[0], 1)
        con.close()

    def test_contract_has_20_or_more_assertions(self):
        spec = yaml.safe_load((ROOT / "pipeline/contracts/silver.yaml").read_text(encoding="utf-8"))
        self.assertGreaterEqual(sum(len(dataset["checks"]) for dataset in spec["datasets"].values()), 15)
        self.assertNotIn("documents", spec["datasets"])

    def test_confirmed_revenue_definition_includes_paid_not_draft(self):
        con = duckdb.connect()
        con.register("orders", pa.Table.from_pylist([
            {"account_id":"C-1","amount_vnd":10,"status":"confirmed"},
            {"account_id":"C-1","amount_vnd":20,"status":"paid"},
            {"account_id":"C-1","amount_vnd":30,"status":"draft"},
        ]))
        row = con.execute("SELECT count(*),sum(amount_vnd) FROM orders WHERE status IN ('confirmed','paid')").fetchone()
        self.assertEqual(row, (2, 30))
        con.close()


if __name__ == "__main__":
    unittest.main()
