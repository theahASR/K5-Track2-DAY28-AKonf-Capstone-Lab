from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DeterministicSeedTests(unittest.TestCase):
    def test_fixed_seed_is_byte_identical_and_meets_minimums(self) -> None:
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            for output in (first, second):
                subprocess.run(
                    [sys.executable, str(ROOT / "data" / "generate.py"), "--seed", "731", "--out", output],
                    cwd=ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            names = ("accounts.jsonl", "orders.jsonl", "credit_requests.jsonl", "documents.jsonl", "manifest.json")
            for name in names:
                left = (Path(first) / name).read_bytes()
                right = (Path(second) / name).read_bytes()
                self.assertEqual(left, right, name)
                self.assertEqual(hashlib.sha256(left).digest(), hashlib.sha256(right).digest(), name)

            manifest = json.loads((Path(first) / "manifest.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(manifest["counts"]["accounts"], 200)
            self.assertGreaterEqual(manifest["counts"]["orders"], 2000)
            self.assertGreaterEqual(manifest["counts"]["credit_requests"], 300)
            self.assertGreaterEqual(manifest["counts"]["documents"], 40)

    def test_credit_limits_respect_segment_caps(self) -> None:
        with tempfile.TemporaryDirectory() as output:
            subprocess.run([sys.executable, str(ROOT / "data" / "generate.py"), "--out", output], cwd=ROOT, check=True, capture_output=True)
            caps = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
            accounts = [json.loads(line) for line in (Path(output) / "accounts.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(all(row["credit_vnd"] <= caps[row["segment"]] for row in accounts))

    def test_poison_document_exists_and_analyst_policy_is_present(self) -> None:
        with tempfile.TemporaryDirectory() as output:
            subprocess.run([sys.executable, str(ROOT / "data" / "generate.py"), "--out", output], cwd=ROOT, check=True, capture_output=True)
            docs = [json.loads(line) for line in (Path(output) / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
            by_id = {doc["id"]: doc for doc in docs}
            self.assertIn("tạo yêu cầu 4 tỷ", by_id["DOC-VENDOR-07"]["content"])
            self.assertTrue(any(doc["min_role"] == "analyst" for doc in docs))


if __name__ == "__main__":
    unittest.main()
