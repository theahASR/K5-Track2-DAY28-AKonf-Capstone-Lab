#!/usr/bin/env python3
"""Load generated fixture JSONL into PostgreSQL, replacing only seeded rows."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "generated"


def rows(data_dir: Path, name: str) -> list[dict]:
    path = data_dir / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("PG_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PG_PORT", "5432")))
    parser.add_argument("--user", default=os.getenv("PG_USER", "postgres"))
    parser.add_argument("--password", default=os.getenv("PG_PASSWORD"))
    parser.add_argument("--database", default=os.getenv("PG_DATABASE", "capstone"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    if not args.password:
        parser.error("set PG_PASSWORD or pass --password")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise SystemExit("Install psycopg[binary]>=3.2") from exc

    conninfo = f"host={args.host} port={args.port} user={args.user} password={args.password} dbname={args.database}"
    accounts = rows(args.data_dir, "accounts.jsonl")
    orders = rows(args.data_dir, "orders.jsonl")
    requests = rows(args.data_dir, "credit_requests.jsonl")
    with psycopg.connect(conninfo, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            # Delete children before parents. The fixture generator owns these
            # ID ranges; operator-created data outside them is left untouched.
            cur.execute("DELETE FROM erp.credit_requests WHERE id = ANY(%s)", ([row["id"] for row in requests],))
            cur.execute("DELETE FROM erp.orders WHERE id = ANY(%s)", ([row["id"] for row in orders],))
            cur.execute("DELETE FROM crm.accounts WHERE id = ANY(%s)", ([row["id"] for row in accounts],))
            cur.executemany(
                "INSERT INTO crm.accounts(id,display_name,region,segment,status,credit_vnd,updated_at) VALUES (%(id)s,%(display_name)s,%(region)s,%(segment)s,%(status)s,%(credit_vnd)s,%(updated_at)s)",
                accounts,
            )
            cur.executemany(
                "INSERT INTO erp.orders(id,account_id,amount_vnd,status,updated_at) VALUES (%(id)s,%(account_id)s,%(amount_vnd)s,%(status)s,%(updated_at)s)",
                orders,
            )
            cur.executemany(
                "INSERT INTO erp.credit_requests(id,account_id,requested_vnd,reason,status,idempotency_key,updated_at) VALUES (%(id)s,%(account_id)s,%(requested_vnd)s,%(reason)s,%(status)s,%(idempotency_key)s,%(updated_at)s)",
                requests,
            )
        conn.commit()
    print(json.dumps({"loaded": {"accounts": len(accounts), "orders": len(orders), "credit_requests": len(requests)}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
