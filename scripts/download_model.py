#!/usr/bin/env python3
"""Download the pinned 384-dimensional multilingual sentence-transformer."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models" / "paraphrase-multilingual-MiniLM-L12-v2"
MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def main() -> None:
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise SystemExit("Install huggingface_hub first: python -m pip install huggingface_hub") from exc

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id=MODEL_ID,
        local_dir=MODEL_DIR,
        ignore_patterns=["*.onnx", "onnx/*", "openvino/*", "*.msgpack"],
    )
    required = ("config.json", "modules.json", "tokenizer.json", "model.safetensors")
    missing = [name for name in required if not (MODEL_DIR / name).exists()]
    if missing:
        raise SystemExit(f"Model download incomplete; missing: {', '.join(missing)}")
    print(f"Model ready at {MODEL_DIR}")


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    main()
