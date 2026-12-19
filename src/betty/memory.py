import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path


MEMORY_FILE = Path("memory.json")
_MEMORY_LOCK = threading.RLock()


def load_memory():
    with _MEMORY_LOCK:
        if not MEMORY_FILE.exists():
            return {}

        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)


def save_memory(key, value):
    with _MEMORY_LOCK:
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
    _mirror_to_store(key, value)


def _mirror_to_store(key, value):
    """Espelha fatos do usuário na memória estruturada v2, se ela já foi aberta."""
    if str(key).startswith("autonomy:") or not isinstance(value, (str, int, float)):
        return
    try:
        from . import memory_store
    except ImportError:
        return
    store = memory_store._store
    if store is None:
        return
    kind = "preference" if "favorit" in str(key) or "prefer" in str(key) else "semantic"
    try:
        store.remember(kind, f"{key}: {value}", key=str(key), source="user")
    except Exception as error:
        print(f"[Betty] Memória estruturada indisponível: {error}")


def get_memory(key):
    memory = load_memory()
    return memory.get(key)


def apply_remote_memory(key, value=None, *, deleted=False):
    """Apply a synced record locally without enqueueing it again."""
    with _MEMORY_LOCK:
        memory = load_memory()
        if deleted:
            memory.pop(key, None)
        else:
            memory[key] = value
        temporary = MEMORY_FILE.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(memory, f, ensure_ascii=False, indent=4)
        os.replace(temporary, MEMORY_FILE)
