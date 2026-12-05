import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


MEMORY_FILE = Path("memory.json")


def load_memory():
    if not MEMORY_FILE.exists():
        return {}

    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_memory(key, value):
    memory = load_memory()
    memory[key] = value
    temporary = MEMORY_FILE.with_suffix(".tmp")
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(memory, f, ensure_ascii=False, indent=4)
    os.replace(temporary, MEMORY_FILE)
    try:
        from .sync_service import enqueue_upsert
        enqueue_upsert(
            "betty_memory",
            str(key),
            {
                "id": str(key),
                "value": value,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                "origin_device_id": "",
                "deleted_at": None,
            },
        )
    except (ImportError, OSError, RuntimeError, ValueError):
        pass


def get_memory(key):
    memory = load_memory()
    return memory.get(key)
