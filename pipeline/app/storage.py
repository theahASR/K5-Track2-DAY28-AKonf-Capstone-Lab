from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.client import Config
from deltalake import DeltaTable, write_deltalake
import pyarrow as pa

from .config import settings


def s3_options() -> dict[str, str]:
    return {
        "AWS_ACCESS_KEY_ID": settings.minio_access_key,
        "AWS_SECRET_ACCESS_KEY": settings.minio_secret_key,
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": settings.minio_endpoint,
        "AWS_ALLOW_HTTP": "true",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
        "AWS_S3_ADDRESSING_STYLE": "path",
    }


def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.minio_endpoint,
        aws_access_key_id=settings.minio_access_key,
        aws_secret_access_key=settings.minio_secret_key,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


def table_uri(relative: str) -> str:
    return f"s3://{settings.lake_bucket}/{relative.strip('/')}"


def ensure_bucket() -> None:
    client = s3_client()
    try:
        client.head_bucket(Bucket=settings.lake_bucket)
    except Exception:
        client.create_bucket(Bucket=settings.lake_bucket)


def read_json(key: str, default: Any = None) -> Any:
    client = s3_client()
    try:
        body = client.get_object(Bucket=settings.lake_bucket, Key=key)["Body"].read()
        return json.loads(body)
    except Exception as exc:
        error = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if error in {"NoSuchKey", "404", "NotFound"}:
            return default
        raise


def write_json(key: str, value: Any) -> None:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    s3_client().put_object(Bucket=settings.lake_bucket, Key=key, Body=body, ContentType="application/json")


def list_keys(prefix: str) -> list[str]:
    paginator = s3_client().get_paginator("list_objects_v2")
    return [item["Key"] for page in paginator.paginate(Bucket=settings.lake_bucket, Prefix=prefix) for item in page.get("Contents", [])]


def write_delta(relative: str, table: pa.Table, mode: str, partition_by: list[str] | None = None) -> int:
    uri = table_uri(relative)
    write_deltalake(uri, table, mode=mode, partition_by=partition_by, storage_options=s3_options())
    return DeltaTable(uri, storage_options=s3_options()).version()


def read_delta(relative: str) -> pa.Table:
    return DeltaTable(table_uri(relative), storage_options=s3_options()).to_pyarrow_table()


def delta_version(relative: str) -> int | None:
    prefix = relative.strip("/") + "/_delta_log/"
    if not any(key.startswith(prefix) for key in list_keys(prefix)):
        return None
    return DeltaTable(table_uri(relative), storage_options=s3_options()).version()
