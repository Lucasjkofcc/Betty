import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .supabase import (
    SupabaseClient,
    SupabaseError,
    device_id,
)
from .sync import SyncEngine
from . import memory as local_memory


_client: SupabaseClient | None = None
_engine: SyncEngine | None = None
_auto_thread: threading.Thread | None = None
_sync_lock = threading.Lock()
_stop_event = threading.Event()
_wake_event = threading.Event()
_internet_state = "desconectado"
_last_error: str | None = None


TABLES = (
    "betty_memory",
    "betty_agenda",
    "betty_contacts",
    "betty_preferences",
)


def bootstrap_local_queue() -> None:
    if _engine is None:
        return
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    memory_path = Path("memory.json")
    if memory_path.exists():
        try:
            memory = json.loads(memory_path.read_text(encoding="utf-8"))
            if isinstance(memory, dict):
                for key, value in memory.items():
                    _engine.enqueue_upsert(
                        "betty_memory",
                        str(key),
                        {"id": str(key), "value": value, "updated_at": now, "deleted_at": None},
                    )
        except (OSError, json.JSONDecodeError):
            pass
    agenda_path = Path("agenda.json")
    if agenda_path.exists():
        try:
            reminders = json.loads(agenda_path.read_text(encoding="utf-8"))
            if isinstance(reminders, list):
                for reminder in reminders:
                    if not isinstance(reminder, dict):
                        continue
                    identifier = str(reminder.get("uuid") or reminder.get("id") or "")
                    if identifier:
                        _engine.enqueue_upsert("betty_agenda", identifier, {
                            "id": identifier,
                            "legacy_id": reminder.get("legacy_id"),
                            "title": reminder.get("title"),
                            "due_at": reminder.get("due_at"),
                            "recurrence": reminder.get("recurrence"),
                            "status": reminder.get("status"),
                            "notified_at": reminder.get("notified_at"),
                            "updated_at": reminder.get("updated_at") or now,
                            "deleted_at": reminder.get("deleted_at"),
                        })
        except (OSError, json.JSONDecodeError):
            pass
    contacts_path = Path("whatsapp_contacts.json")
    if contacts_path.exists():
        try:
            contacts = json.loads(contacts_path.read_text(encoding="utf-8"))
            if isinstance(contacts, dict):
                for name, phone in contacts.items():
                    _engine.enqueue_upsert("betty_contacts", str(name), {
                        "id": str(name),
                        "name": str(name),
                        "phone": str(phone),
                        "updated_at": now,
                        "deleted_at": None,
                    })
        except (OSError, json.JSONDecodeError):
            pass
    preferences_path = Path("preferences.json")
    if preferences_path.exists():
        try:
            preferences = json.loads(preferences_path.read_text(encoding="utf-8"))
            if isinstance(preferences, dict):
                for key, value in preferences.items():
                    _engine.enqueue_upsert("betty_preferences", str(key), {
                        "id": str(key),
                        "scope": "global",
                        "value": value,
                        "updated_at": now,
                        "deleted_at": None,
                    })
        except (OSError, json.JSONDecodeError):
            pass


def get_sync() -> tuple[SupabaseClient | None, SyncEngine]:
    global _client, _engine
    if _engine is not None:
        return _client, _engine
    identifier = device_id()
    try:
        _client = SupabaseClient()
        _client.recover_session()
    except SupabaseError:
        _client = None
    _engine = SyncEngine(supabase=_client, device_id=identifier)
    bootstrap_local_queue()
    start_auto_sync()
    return _client, _engine


def set_authenticated_client(client: SupabaseClient) -> None:
    global _client, _engine
    _client = client
    if _engine is None:
        _engine = SyncEngine(supabase=client, device_id=device_id())
    else:
        _engine.supabase = client


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _apply_memory_remote(record: dict[str, Any]) -> None:
    identifier = str(record.get("id") or "")
    if not identifier:
        return
    if record.get("deleted_at"):
        local_memory.apply_remote_memory(identifier, deleted=True)
    elif "value" in record:
        local_memory.apply_remote_memory(identifier, record["value"])


def _apply_agenda_remote(record: dict[str, Any]) -> None:
    path = Path("agenda.json")
    try:
        reminders = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except (OSError, json.JSONDecodeError):
        reminders = []
    if not isinstance(reminders, list):
        reminders = []
    identifier = str(record.get("id") or "")
    reminders = [item for item in reminders if isinstance(item, dict) and str(item.get("uuid") or item.get("id")) != identifier]
    if not record.get("deleted_at"):
        reminders.append({
            "id": identifier,
            "uuid": identifier,
            "legacy_id": record.get("legacy_id"),
            "title": record.get("title"),
            "due_at": record.get("due_at"),
            "recurrence": record.get("recurrence"),
            "status": record.get("status"),
            "notified_at": record.get("notified_at"),
            "updated_at": record.get("updated_at"),
            "origin_device_id": record.get("origin_device_id"),
            "deleted_at": None,
        })
    _write_json_atomic(path, reminders)


def _apply_contacts_remote(record: dict[str, Any]) -> None:
    path = Path("whatsapp_contacts.json")
    try:
        contacts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        contacts = {}
    if not isinstance(contacts, dict):
        contacts = {}
    identifier = str(record.get("id") or record.get("name") or "")
    name = str(record.get("name") or identifier)
    if record.get("deleted_at"):
        contacts.pop(name, None)
    elif isinstance(record.get("phone"), str):
        contacts[name] = record["phone"]
    _write_json_atomic(path, contacts)


def _apply_preferences_remote(record: dict[str, Any]) -> None:
    path = Path("preferences.json")
    try:
        preferences = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        preferences = {}
    if not isinstance(preferences, dict):
        preferences = {}
    identifier = str(record.get("id") or "")
    if record.get("deleted_at"):
        preferences.pop(identifier, None)
    elif "value" in record:
        preferences[identifier] = record["value"]
    _write_json_atomic(path, preferences)


def synchronization_collections() -> dict[str, Callable[[dict[str, Any]], None]]:
    return {
        "betty_memory": _apply_memory_remote,
        "betty_agenda": _apply_agenda_remote,
        "betty_contacts": _apply_contacts_remote,
        "betty_preferences": _apply_preferences_remote,
    }


def synchronize_now() -> dict[str, int]:
    global _internet_state, _last_error
    if not _sync_lock.acquire(blocking=False):
        return {"sent": 0, "received": 0, "skipped": 1}
    try:
        client, engine = get_sync()
        if client is None or not client.is_connected():
            _internet_state = "desconectado"
            return {"sent": 0, "received": 0}
        _internet_state = "conectado" if client.internet_available() else "offline"
        if _internet_state != "conectado":
            return {"sent": 0, "received": 0}
        try:
            result = engine.synchronize(synchronization_collections())
            _last_error = None
            return result
        except SupabaseError as error:
            _last_error = str(error)
            _internet_state = "erro"
            return {"sent": 0, "received": 0}
    finally:
        _sync_lock.release()


def start_auto_sync() -> None:
    global _auto_thread
    if _auto_thread is not None and _auto_thread.is_alive():
        return

    _stop_event.clear()
    interval = float(os.environ.get("BETTY_SYNC_INTERVAL_SECONDS", "60"))
    interval = max(5.0, interval)

    def loop() -> None:
        from . import features

        while not _stop_event.is_set():
            if features.should_run("sync"):
                synchronize_now()
            _wake_event.clear()
            _wake_event.wait(max(5.0, features.interval("sync", interval) or interval))

    _auto_thread = threading.Thread(
        target=loop,
        name="betty-supabase-sync",
        daemon=True,
    )
    _auto_thread.start()


def stop_auto_sync() -> None:
    _stop_event.set()
    _wake_event.set()


def request_sync() -> None:
    """Wake the existing synchronization thread without starting a new thread."""
    _wake_event.set()


def shutdown_sync(timeout: float = 8.0, *, full_sync: bool = True) -> bool:
    global _client, _engine
    deadline = time.monotonic() + max(0.0, timeout)
    stop_auto_sync()
    thread = _auto_thread
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        try:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        except KeyboardInterrupt:
            _last_error = "encerramento interrompido enquanto aguardava sincronização"
            return False
        if thread.is_alive():
            # Keep the database and client open while the worker may still use them.
            _last_error = "tempo limite aguardando sincronização automática"
            return False

    engine = _engine
    client = _client
    sync_succeeded = True
    sync_can_close_engine = True
    pending_before = engine.pending_count() if engine is not None else 0

    if engine is not None and client is not None and client.is_connected():
        if client.internet_available():
            try:
                result = {"done": False, "succeeded": False}

                def sync_worker() -> None:
                    try:
                        if full_sync:
                            engine.synchronize(synchronization_collections())
                        else:
                            engine.flush()
                        result["succeeded"] = engine.pending_count() == 0
                    except SupabaseError as error:
                        result["error"] = str(error)
                    finally:
                        result["done"] = True

                worker = threading.Thread(
                    target=sync_worker,
                    name="betty-final-sync",
                    daemon=True,
                )
                worker.start()
                try:
                    worker.join(timeout=max(0.0, deadline - time.monotonic()))
                except KeyboardInterrupt:
                    sync_succeeded = False
                    sync_can_close_engine = False
                    _last_error = "encerramento interrompido durante sincronização final"
                if not result["done"]:
                    sync_succeeded = False
                    sync_can_close_engine = False
                    if _last_error is None:
                        _last_error = "timeout global do encerramento"
                else:
                    sync_succeeded = bool(result["succeeded"])
                    if "error" in result:
                        sync_succeeded = False
                        _last_error = str(result["error"])
                if sync_succeeded:
                    _last_error = None
            except (SupabaseError, sqlite3.Error, OSError) as error:
                sync_succeeded = False
                _last_error = str(error)
        else:
            sync_succeeded = pending_before == 0
            _internet_state = "offline"
    elif engine is not None and pending_before:
        sync_succeeded = False

    if sync_can_close_engine:
        try:
            if engine is not None:
                engine.close()
                _engine = None
        except sqlite3.Error as error:
            sync_succeeded = False
            _last_error = str(error)
        finally:
            if client is not None:
                client.close()
                _client = None
    return sync_succeeded


def detailed_status() -> dict[str, Any]:
    client, engine = get_sync()
    status = engine.status()
    return {
        "configured": client is not None,
        "connection": _internet_state,
        "authenticated": bool(client and client.is_connected()),
        "email": client.account_email() if client else None,
        "device_id": status["device_id"],
        "pending": status["pending"],
        "last_success": max(
            (row["last_success"] for row in status["tables"] if row.get("last_success")),
            default=None,
        ),
        "last_error": _last_error,
        "tables": {
            table: next(
                (
                    {
                        "cursor": row.get("cursor"),
                        "initial_done": bool(row.get("initial_done")),
                        "last_success": row.get("last_success"),
                        "last_error": row.get("last_error"),
                    }
                    for row in status["tables"]
                    if row["table_name"] == table
                ),
                {"state": "indisponível"},
            )
            for table in TABLES
        },
    }


def enqueue_upsert(table_name: str, record_id: str, record: dict[str, Any]) -> None:
    _, engine = get_sync()
    engine.enqueue_upsert(table_name, record_id, record)
    request_sync()


def enqueue_delete(table_name: str, record_id: str) -> None:
    _, engine = get_sync()
    engine.enqueue_delete(table_name, record_id)
    request_sync()
