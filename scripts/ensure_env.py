from __future__ import annotations

import base64
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
content = path.read_text(encoding="utf-8") if path.exists() else ""
existing = {line.split("=", 1)[0] for line in content.splitlines() if "=" in line and not line.startswith("#")}
values = {
    "AIRFLOW_WEBSERVER_SECRET": secrets.token_urlsafe(32),
    "AIRFLOW_ADMIN_PASSWORD": secrets.token_urlsafe(24),
    "AIRFLOW_FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
}
for name, value in values.items():
    if name not in existing:
        content += f"\n{name}={value}"
path.write_text(content, encoding="utf-8")
