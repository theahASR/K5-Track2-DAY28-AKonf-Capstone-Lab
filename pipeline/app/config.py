from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    pipeline_token: str = os.getenv("PIPELINE_TOKEN", "")
    kafka_bootstrap: str = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    topics: tuple[str, ...] = ("vin.crm.accounts", "vin.erp.orders", "vin.erp.credit_requests")
    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
    minio_access_key: str = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
    minio_secret_key: str = os.getenv("MINIO_SECRET_KEY", "")
    lake_bucket: str = os.getenv("LAKE_BUCKET", "lake")
    pg_host: str = os.getenv("PG_HOST", "postgres")
    pg_port: int = int(os.getenv("PG_PORT", "5432"))
    pg_database: str = os.getenv("PG_DATABASE", "capstone")
    pg_user: str = os.getenv("PG_USER", "ingest")
    pg_password: str = os.getenv("PG_PASSWORD", "")
    litellm_url: str = os.getenv("LITELLM_URL", "http://litellm:4000")
    litellm_key: str = os.getenv("LITELLM_MASTER_KEY", "")
    qdrant_url: str = os.getenv("QDRANT_URL", "http://qdrant:6333")
    qdrant_key: str = os.getenv("QDRANT_API_KEY", "")
    document_dir: str = os.getenv("DOCUMENT_DIR", "/data")
    contract_path: str = os.getenv("CONTRACT_PATH", "/app/contracts/silver.yaml")
    state_dir: str = os.getenv("PIPELINE_STATE_DIR", "/tmp/day28-pipeline")


settings = Settings()
