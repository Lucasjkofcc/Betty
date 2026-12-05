from typing import Any

from .supabase import (
    SupabaseClient,
    SupabaseError,
    device_id,
)
from .sync import SyncEngine


_client: SupabaseClient | None = None
_engine: SyncEngine | None = None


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
    return _client, _engine


def enqueue_upsert(table_name: str, record_id: str, record: dict[str, Any]) -> None:
    _, engine = get_sync()
    engine.enqueue_upsert(table_name, record_id, record)


def enqueue_delete(table_name: str, record_id: str) -> None:
    _, engine = get_sync()
    engine.enqueue_delete(table_name, record_id)
