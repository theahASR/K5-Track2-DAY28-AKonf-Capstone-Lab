#!/usr/bin/env python3
"""Wait for Kafka Connect and register the Postgres Debezium connector."""
from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = os.getenv("CONNECT_URL", "http://connect:8083").rstrip("/")


def request(method: str, path: str, payload: object | None = None) -> tuple[int, bytes]:
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(f"{BASE}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def main() -> None:
    for attempt in range(60):
        try:
            status, _ = request("GET", "/connectors")
            if status == 200:
                break
        except Exception:
            pass
        time.sleep(2)
    else:
        raise SystemExit("Kafka Connect did not become ready")

    config = {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "database.hostname": os.getenv("PG_HOST", "postgres"),
        "database.port": os.getenv("PG_PORT", "5432"),
        "database.user": os.environ["PG_USER"],
        "database.password": os.environ["PG_PASSWORD"],
        "database.dbname": os.getenv("PG_DATABASE", "capstone"),
        "topic.prefix": "vin",
        "plugin.name": "pgoutput",
        "publication.name": "day28_publication",
        "publication.autocreate.mode": "disabled",
        "slot.name": "day28_debezium_slot",
        "snapshot.mode": "initial",
        "schema.include.list": "crm,erp",
        "table.include.list": "crm.accounts,erp.orders,erp.credit_requests",
        "tombstones.on.delete": "true",
        "decimal.handling.mode": "string",
        "time.precision.mode": "connect",
        "heartbeat.interval.ms": "10000",
        "include.schema.changes": "false",
    }
    status, body = request("GET", "/connectors/postgres-crm-erp")
    if status == 200:
        print("Connector postgres-crm-erp already exists; registration is idempotent.")
        return
    if status != 404:
        raise SystemExit(f"Unexpected connector lookup: HTTP {status} {body[:300]!r}")
    status, body = request("POST", "/connectors", {"name": "postgres-crm-erp", "config": config})
    if status not in (200, 201):
        raise SystemExit(f"Connector registration failed: HTTP {status} {body[:1000]!r}")
    print("Registered postgres-crm-erp; initial snapshot will publish vin.crm.accounts and vin.erp.* topics.")


if __name__ == "__main__":
    main()
