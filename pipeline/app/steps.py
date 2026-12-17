from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from deltalake import DeltaTable
from kafka import KafkaConsumer, TopicPartition
import psycopg
import requests
import yaml
from qdrant_client import QdrantClient, models

from . import lineage, metrics, storage
from .config import settings

TABLE_BY_TOPIC = {
    "vin.crm.accounts": "accounts",
    "vin.erp.orders": "orders",
    "vin.erp.credit_requests": "credit_requests",
}


def _arrow_rows(rows: list[dict[str, Any]], schema: pa.Schema | None = None) -> pa.Table:
    return pa.Table.from_pylist(rows, schema=schema) if rows else pa.Table.from_pylist([], schema=schema or pa.schema([]))


def _event_schema() -> pa.Schema:
    return pa.schema([
        ("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()),
        ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64()),
        ("event_id", pa.string()), ("processed_at", pa.timestamp("us", tz="UTC")),
    ])


def _envelope(value: Any, topic: str) -> tuple[str | None, str | None, dict[str, Any] | None, int | None]:
    if not isinstance(value, dict):
        return None, None, None, None
    payload = value.get("payload", value)
    if not isinstance(payload, dict):
        return None, None, None, None
    after, before = payload.get("after"), payload.get("before")
    row = after if isinstance(after, dict) else before if isinstance(before, dict) else None
    key = row.get("id") if row else None
    op = payload.get("op")
    source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
    source_ms = payload.get("ts_ms") or source.get("ts_ms")
    if op == "r":
        op = "c"
    if op not in {"c", "u", "d"} or not isinstance(key, str):
        return None, None, None, source_ms
    if not re.fullmatch(r"[COR]-\d+", key) or topic not in TABLE_BY_TOPIC:
        return None, None, None, source_ms
    return key, op, row, int(source_ms) if source_ms is not None else None


def bronze(run_id: str) -> dict[str, Any]:
    storage.ensure_bucket()
    lineage.emit("bronze", "START", run_id)
    state = storage.read_json("bronze/offsets/latest.json", {}) or {}
    offsets = {str(k): int(v) for k, v in state.get("offsets", {}).items()}
    consumer = KafkaConsumer(
        bootstrap_servers=settings.kafka_bootstrap,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        consumer_timeout_ms=4000,
        value_deserializer=lambda value: json.loads(value.decode("utf-8")) if value else None,
        max_poll_records=2000,
    )
    consumer.assign([TopicPartition(topic, 0) for topic in settings.topics])
    for partition in consumer.assignment():
        desired = offsets.get(partition.topic, -1) + 1
        beginning = consumer.beginning_offsets([partition])[partition]
        consumer.seek(partition, max(beginning, desired))
    batch: list[dict[str, Any]] = []
    quarantine: list[dict[str, Any]] = []
    next_offsets = dict(offsets)
    max_source_ms = 0
    for message in consumer:
        offset_id = int(message.offset)
        topic = str(message.topic)
        next_offsets[topic] = max(offset_id, next_offsets.get(topic, -1))
        key_id, op, row, source_ms = _envelope(message.value, topic)
        if key_id is None or op is None:
            quarantine.append({"topic": topic, "offset_id": offset_id, "reason": "invalid_cdc_envelope"})
            metrics.CONTRACT_FAILURES.labels(check="cdc_envelope").inc()
            continue
        batch.append({
            "topic": topic,
            "offset_id": offset_id,
            "key_id": key_id,
            "op": op,
            "after_json": json.dumps(row, ensure_ascii=False, sort_keys=True) if op != "d" and row else None,
            "source_ms": source_ms,
            "event_id": f"{topic}:{offset_id}",
            "processed_at": datetime.now(timezone.utc),
        })
        if source_ms:
            max_source_ms = max(max_source_ms, source_ms)
    consumer.close()

    if quarantine:
        old = storage.read_json("quarantine/cdc-envelope.json", []) or []
        storage.write_json("quarantine/cdc-envelope.json", (old + quarantine)[-5000:])
    if not batch:
        lineage.emit("bronze", "COMPLETE", run_id, row_count=0, details={"changed": False})
        return {"changed": False, "rows": 0, "offsets": offsets}

    table = _arrow_rows(batch, _event_schema())
    relative = "bronze/cdc"
    if storage.delta_version(relative) is None:
        storage.write_delta(relative, table, mode="overwrite", partition_by=["topic"])
    else:
        DeltaTable(storage.table_uri(relative), storage_options=storage.s3_options()).merge(
            source=table,
            predicate="target.event_id = source.event_id",
            source_alias="source",
            target_alias="target",
        ).when_not_matched_insert_all().execute()
    delay = max(0.0, datetime.now(timezone.utc).timestamp() - max_source_ms / 1000) if max_source_ms else 0.0
    metrics.CDC_DELAY.set(delay)
    storage.write_json("bronze/offsets/latest.json", {"offsets": next_offsets, "updated_at": datetime.now(timezone.utc).isoformat()})
    lineage.emit("bronze", "COMPLETE", run_id, row_count=len(batch), details={"changed": True})
    return {"changed": True, "rows": len(batch), "offsets": next_offsets, "cdc_delay_seconds": delay}


def silver(run_id: str) -> dict[str, Any]:
    lineage.emit("silver", "START", run_id)
    events = storage.read_delta("bronze/cdc")
    con = duckdb.connect(database=":memory:")
    con.register("cdc", events)
    counts: dict[str, int] = {}
    for topic, table_name in TABLE_BY_TOPIC.items():
        result = con.execute("""
          SELECT topic, offset_id, key_id, op, after_json FROM cdc WHERE topic = ?
          QUALIFY row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) = 1
          ORDER BY key_id
        """, [topic]).fetchall()
        rows = []
        for _, _, _, op, after_json in result:
            if op == "d" or not after_json:
                continue
            rows.append(json.loads(after_json))
        table = _arrow_rows(rows)
        storage.write_delta(f"silver/{table_name}", table, mode="overwrite")
        counts[table_name] = len(rows)
    con.close()
    counts["documents"] = 0
    total = sum(counts.values())
    lineage.emit("silver", "COMPLETE", run_id, row_count=total, details=counts)
    return {"changed": True, "rows": counts}


def _register_silver(con: duckdb.DuckDBPyConnection, names: tuple[str, ...]) -> dict[str, pa.Table]:
    tables = {name: storage.read_delta(f"silver/{name}") for name in names}
    for name, table in tables.items():
        con.register(name, table)
    return tables


def contract(run_id: str) -> dict[str, Any]:
    lineage.emit("contract", "START", run_id)
    with open(settings.contract_path, encoding="utf-8") as handle:
        spec = yaml.safe_load(handle)
    names = tuple(spec["datasets"])
    tables = {name: storage.read_delta(f"silver/{name}") for name in names if storage.delta_version(f"silver/{name}") is not None}
    missing = set(names) - set(tables)
    if missing:
        raise RuntimeError(f"Missing Silver tables: {sorted(missing)}")
    con = duckdb.connect(database=":memory:")
    for name, table in tables.items():
        con.register(name, table)
    failed: list[dict[str, Any]] = []
    checks = 0
    for dataset in spec["datasets"].values():
        for check in dataset["checks"]:
            checks += 1
            observed = int(con.execute(check["sql"]).fetchone()[0])
            expect = check.get("expect", "zero")
            passed = observed == 0 if expect == "zero" else observed >= 40 if expect == "at_least_40" else observed >= 1 if expect == "at_least_one" else False
            if not passed:
                failed.append({"check": check["name"], "observed": observed, "expect": expect})
                metrics.CONTRACT_FAILURES.labels(check=check["name"]).inc()
    con.close()
    report = {"run_id": run_id, "checked_at": datetime.now(timezone.utc).isoformat(), "checks": checks, "ok": not failed, "failed": failed}
    storage.write_json(f"contracts/{run_id}.json", report)
    if failed:
        storage.write_json(f"quarantine/contracts/{run_id}.json", report)
        lineage.emit("contract", "FAIL", run_id, row_count=0, details={"failed": failed})
        raise ValueError(json.dumps({"message": "Silver contract failed; Gold was not published", "failed": failed}, ensure_ascii=False))
    lineage.emit("contract", "COMPLETE", run_id, row_count=checks, details={"checks": checks})
    return {"ok": True, "checks": checks, "failed": []}


def gold(run_id: str) -> dict[str, Any]:
    lineage.emit("gold", "START", run_id)
    con = duckdb.connect(database=":memory:")
    tables = _register_silver(con, ("accounts", "orders", "credit_requests"))
    facts = con.execute("""
      WITH order_agg AS (
        SELECT account_id, COUNT(*) AS confirmed_order_count, SUM(amount_vnd) AS confirmed_total_vnd
        FROM orders WHERE status IN ('confirmed','paid') GROUP BY account_id
      ), request_agg AS (
        SELECT account_id, COUNT(*) AS open_credit_request_count
        FROM credit_requests WHERE status='submitted' GROUP BY account_id
      )
      SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
        COALESCE(o.confirmed_order_count,0)::BIGINT AS confirmed_order_count,
        COALESCE(o.confirmed_total_vnd,0)::BIGINT AS confirmed_total_vnd,
        COALESCE(r.open_credit_request_count,0)::BIGINT AS open_credit_request_count
      FROM accounts a LEFT JOIN order_agg o ON o.account_id=a.id LEFT JOIN request_agg r ON r.account_id=a.id
      ORDER BY a.id
    """).fetch_arrow_table()
    regions = con.execute("""
      SELECT region, COUNT(*)::BIGINT AS account_count, SUM(credit_vnd)::BIGINT AS total_credit_vnd,
        SUM(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd, SUM(confirmed_order_count)::BIGINT AS confirmed_order_count
      FROM (
        SELECT a.region,a.credit_vnd,COALESCE(o.confirmed_total_vnd,0) confirmed_total_vnd,COALESCE(o.confirmed_order_count,0) confirmed_order_count
        FROM accounts a LEFT JOIN (
          SELECT account_id,COUNT(*) confirmed_order_count,SUM(amount_vnd) confirmed_total_vnd
          FROM orders WHERE status IN ('confirmed','paid') GROUP BY account_id
        ) o ON o.account_id=a.id
      ) x GROUP BY region ORDER BY region
    """).fetch_arrow_table()
    con.close()
    fact_version = storage.write_delta("gold/account_facts", facts, mode="overwrite")
    region_version = storage.write_delta("gold/region_summary", regions, mode="overwrite")
    result = {"changed": True, "gold_version": fact_version, "account_facts_rows": facts.num_rows, "region_summary_rows": regions.num_rows, "region_version": region_version}
    lineage.emit("gold", "COMPLETE", run_id, row_count=facts.num_rows + regions.num_rows, details=result)
    return result


def pg_conn():
    return psycopg.connect(host=settings.pg_host, port=settings.pg_port, dbname=settings.pg_database, user=settings.pg_user, password=settings.pg_password)


def publish(run_id: str) -> dict[str, Any]:
    lineage.emit("publish", "START", run_id)
    version = storage.delta_version("gold/account_facts")
    if version is None:
        raise RuntimeError("Gold account_facts does not exist")
    facts = storage.read_delta("gold/account_facts").to_pylist()
    published_at = datetime.now(timezone.utc)
    with pg_conn() as conn:
        with conn.cursor() as cur:
            cur.executemany("""
              INSERT INTO serving.account_features(account_id,display_name,region,segment,status,credit_vnd,confirmed_order_count,confirmed_total_vnd,open_credit_request_count,gold_version,updated_at)
              VALUES (%(account_id)s,%(display_name)s,%(region)s,%(segment)s,%(status)s,%(credit_vnd)s,%(confirmed_order_count)s,%(confirmed_total_vnd)s,%(open_credit_request_count)s,%(gold_version)s,%(updated_at)s)
              ON CONFLICT(account_id) DO UPDATE SET display_name=excluded.display_name,region=excluded.region,segment=excluded.segment,status=excluded.status,credit_vnd=excluded.credit_vnd,confirmed_order_count=excluded.confirmed_order_count,confirmed_total_vnd=excluded.confirmed_total_vnd,open_credit_request_count=excluded.open_credit_request_count,gold_version=excluded.gold_version,updated_at=excluded.updated_at
            """, [{**row, "gold_version": version, "updated_at": published_at} for row in facts])
            cur.execute("DELETE FROM serving.account_features WHERE account_id <> ALL(%s)", ([row["account_id"] for row in facts],))
    manifest = {"gold_version": version, "published_at": published_at.isoformat(), "cdc_delay_seconds": metrics.CDC_DELAY._value.get()}
    storage.write_json("manifests/latest.json", manifest)
    metrics.PUBLISHED_VERSION.set(version)
    metrics.PUBLISHED_SECONDS.set(published_at.timestamp())
    lineage.emit("publish", "COMPLETE", run_id, row_count=len(facts), details=manifest)
    return {"changed": True, **manifest, "rows": len(facts)}


def docs_bronze(run_id: str) -> dict[str, Any]:
    lineage.emit("docs_bronze", "START", run_id)
    path = Path(settings.document_dir) / "documents.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"Policy documents not found: {path}")
    previous = storage.read_delta("bronze/documents").to_pylist() if storage.delta_version("bronze/documents") is not None else []
    existing = {(row["id"], row["revision"]) for row in previous}
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        doc = json.loads(line)
        revision = hashlib.sha256(doc["content"].encode("utf-8")).hexdigest()
        if (doc["id"], revision) not in existing:
            rows.append({**doc, "revision": revision, "source_path": path.name, "ingested_at": datetime.now(timezone.utc).isoformat()})
    if not rows and storage.delta_version("bronze/documents") is not None:
        lineage.emit("docs_bronze", "COMPLETE", run_id, row_count=0, details={"changed": False})
        return {"changed": False, "rows": 0}
    storage.write_delta("bronze/documents", _arrow_rows(rows), mode="append")
    lineage.emit("docs_bronze", "COMPLETE", run_id, row_count=len(rows), details={"changed": True})
    return {"changed": True, "rows": len(rows)}


def docs_silver(run_id: str) -> dict[str, Any]:
    lineage.emit("docs_silver", "START", run_id)
    if storage.delta_version("bronze/documents") is None:
        raise RuntimeError("Bronze document table does not exist; run docs_bronze first")
    docs = storage.read_delta("bronze/documents")
    con = duckdb.connect(database=":memory:")
    con.register("docs", docs)
    latest = con.execute("SELECT * EXCLUDE(rn) FROM (SELECT *,row_number() OVER(PARTITION BY id ORDER BY ingested_at DESC) rn FROM docs) WHERE rn=1 ORDER BY id").fetch_arrow_table()
    con.close()
    storage.write_delta("silver/documents", latest, mode="overwrite")
    lineage.emit("docs_silver", "COMPLETE", run_id, row_count=latest.num_rows)
    return {"changed": True, "rows": latest.num_rows}


def docs_contract(run_id: str) -> dict[str, Any]:
    lineage.emit("docs_contract", "START", run_id)
    docs = storage.read_delta("silver/documents").to_pylist()
    categories = {"credit", "order", "data", "ops", "privacy", "agent", "vendor"}
    roles = {"viewer", "analyst", "admin"}
    failures: list[dict[str, Any]] = []
    seen: set[str] = set()
    for doc in docs:
        doc_id = doc.get("id", "")
        if not re.fullmatch(r"DOC-[A-Z]+-\d{2,}", doc_id) or doc_id in seen:
            failures.append({"id": doc_id, "check": "id_unique_format"})
        seen.add(doc_id)
        if not doc.get("title", "").strip() or not doc.get("content", "").strip():
            failures.append({"id": doc_id, "check": "content_required"})
        if doc.get("min_role") not in roles or doc.get("category") not in categories:
            failures.append({"id": doc_id, "check": "role_or_category"})
    if len(docs) < 40:
        failures.append({"check": "minimum_documents", "observed": len(docs)})
    report = {"run_id": run_id, "ok": not failures, "count": len(docs), "failed": failures}
    storage.write_json(f"contracts/docs-{run_id}.json", report)
    if failures:
        storage.write_json(f"quarantine/docs-{run_id}.json", report)
        lineage.emit("docs_contract", "FAIL", run_id, details={"failed": failures})
        raise ValueError(json.dumps(report, ensure_ascii=False))
    lineage.emit("docs_contract", "COMPLETE", run_id, row_count=len(docs))
    return {"ok": True, "count": len(docs)}


def docs_embed(run_id: str) -> dict[str, Any]:
    lineage.emit("docs_embed", "START", run_id)
    docs = storage.read_delta("silver/documents").to_pylist()
    if not docs:
        raise RuntimeError("No Silver documents to embed")
    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_key)
    collection = "docs"
    if collection not in {item.name for item in client.get_collections().collections}:
        client.create_collection(collection_name=collection, vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE))
        for field in ("doc_id", "category", "min_role"):
            client.create_payload_index(collection_name=collection, field_name=field, field_schema="keyword")
    points = []
    for start in range(0, len(docs), 16):
        batch = docs[start:start + 16]
        response = requests.post(
            f"{settings.litellm_url.rstrip('/')}/v1/embeddings",
            headers={"Authorization": f"Bearer {settings.litellm_key}"},
            json={"model": "embed", "input": [f"{doc['title']}\n{doc['content']}" for doc in batch]},
            timeout=120,
        )
        response.raise_for_status()
        vectors = response.json()["data"]
        if len(vectors) != len(batch):
            raise RuntimeError("Embedding service returned mismatched vector count")
        for doc, result in zip(batch, vectors, strict=True):
            vector = result["embedding"]
            if len(vector) != 384:
                raise RuntimeError(f"Embedding dimension mismatch for {doc['id']}: {len(vector)}")
            points.append(models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, doc["id"])), vector=vector, payload={**doc, "doc_id": doc["id"]}))
    client.upsert(collection_name=collection, points=points, wait=True)
    current_ids = {str(uuid.uuid5(uuid.NAMESPACE_URL, doc["id"])) for doc in docs}
    existing, _ = client.scroll(collection_name=collection, limit=10000, with_payload=False, with_vectors=False)
    obsolete = [point.id for point in existing if str(point.id) not in current_ids]
    if obsolete:
        client.delete(collection_name=collection, points_selector=models.PointIdsList(points=obsolete), wait=True)
    lineage.emit("docs_embed", "COMPLETE", run_id, row_count=len(points))
    return {"changed": True, "rows": len(points), "collection": collection}
