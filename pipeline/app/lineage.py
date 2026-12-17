from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from . import storage


def emit(step: str, event_type: str, run_id: str, *, row_count: int | None = None, details: dict[str, Any] | None = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    event = {
        "eventType": event_type,
        "eventTime": now.isoformat(),
        "run": {"runId": f"{run_id}:{step}:{uuid.uuid4().hex[:8]}"},
        "job": {"namespace": "vin-day28", "name": step},
        "producer": "https://github.com/vin-day28/pipeline",
        "inputs": [],
        "outputs": [],
        "facets": {"day28": {"step": step, "rowCount": row_count, **(details or {})}},
    }
    suffix = f"{int(now.timestamp() * 1_000_000)}-{uuid.uuid4().hex[:8]}"
    storage.write_json(f"lineage/{now.strftime('%Y%m%d')}/{suffix}.json", event)
    return event
