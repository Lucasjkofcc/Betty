import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .platform import betty_data_dir
from .supabase import SupabaseClient, SupabaseError


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SyncEngine:
    def __init__(
        self,
        supabase: SupabaseClient | None = None,
        database: Path | None = None,
        device_id: str | None = None,
    ) -> None:
        self.database = database or (betty_data_dir() / "sync.sqlite3")
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.supabase = supabase
        self.device_id = device_id or ""
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.database, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock:
            self._connection.executescript(
                """
                create table if not exists sync_state (
                    table_name text primary key,
                    cursor text,
                    initial_done integer not null default 0,
                    last_success text,
                    last_error text
                );
                create table if not exists sync_queue (
                    operation_id text primary key,
                    table_name text not null,
                    record_id text not null,
                    operation text not null,
                    payload text,
                    owner_user_id text,
                    attempts integer not null default 0,
                    created_at text not null,
                    updated_at text not null
                );
                create table if not exists sync_conflicts (
                    id integer primary key autoincrement,
                    table_name text not null,
                    record_id text not null,
                    local_payload text,
                    remote_payload text,
                    reason text not null,
                    created_at text not null
                );
                create table if not exists local_records (
                    table_name text not null,
                    record_id text not null,
                    payload text not null,
                    updated_at text not null,
                    primary key (table_name, record_id)
                );
                """
            )
            try:
                self._connection.execute(
                    "alter table sync_queue add column owner_user_id text"
                )
            except sqlite3.OperationalError:
                pass
            self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def enqueue_upsert(
        self,
        table_name: str,
        record_id: str,
        record: dict[str, Any],
        *,
        operation_id: str | None = None,
    ) -> None:
        if operation_id is None:
            operation_id = f"{table_name}:{record_id}:upsert"
        payload = dict(record)
        payload.setdefault("updated_at", utc_now())
        payload.setdefault("origin_device_id", self.device_id)
        now = utc_now()
        owner_user_id = (
            self.supabase.user_id()
            if self.supabase is not None and self.supabase.is_connected()
            else None
        )
        with self._lock:
            self._connection.execute(
                """
                insert or replace into sync_queue
                    (operation_id, table_name, record_id, operation, payload, owner_user_id, attempts, created_at, updated_at)
                values (?, ?, ?, 'upsert', ?, ?, 0, ?, ?)
                """,
                (operation_id, table_name, record_id, json.dumps(payload), owner_user_id, now, now),
            )
            self._connection.execute(
                """
                insert or replace into local_records
                    (table_name, record_id, payload, updated_at)
                values (?, ?, ?, ?)
                """,
                (table_name, record_id, json.dumps(payload), payload["updated_at"]),
            )
            self._connection.commit()

    def enqueue_delete(self, table_name: str, record_id: str) -> None:
        now = utc_now()
        payload = {
            "id": record_id,
            "deleted_at": now,
            "updated_at": now,
            "origin_device_id": self.device_id,
        }
        owner_user_id = (
            self.supabase.user_id()
            if self.supabase is not None and self.supabase.is_connected()
            else None
        )
        with self._lock:
            self._connection.execute(
                """
                insert or replace into sync_queue
                    (operation_id, table_name, record_id, operation, payload, owner_user_id, attempts, created_at, updated_at)
                values (?, ?, ?, 'delete', ?, ?, 0, ?, ?)
                """,
                (f"{table_name}:{record_id}:delete:{now}", table_name, record_id,
                 json.dumps(payload), owner_user_id, now, now),
            )
            self._connection.execute(
                "delete from local_records where table_name=? and record_id=?",
                (table_name, record_id),
            )
            self._connection.commit()

    def pending_count(self) -> int:
        with self._lock:
            row = self._connection.execute(
                "select count(*) from sync_queue"
            ).fetchone()
            return int(row[0])

    def status(self) -> dict[str, Any]:
        with self._lock:
            states = [
                dict(row)
                for row in self._connection.execute(
                    "select table_name, cursor, initial_done, last_success, last_error from sync_state"
                )
            ]
        return {
            "device_id": self.device_id,
            "pending": self.pending_count(),
            "connected": bool(self.supabase and self.supabase.is_connected()),
            "tables": states,
        }

    def flush(self) -> int:
        if self.supabase is None or not self.supabase.is_connected():
            return 0
        sent = 0
        current_user_id = self.supabase.user_id()
        with self._lock:
            rows = list(
                self._connection.execute(
                    "select * from sync_queue order by created_at"
                )
            )
        for row in rows:
            owner_user_id = row["owner_user_id"] if "owner_user_id" in row.keys() else None
            if owner_user_id and current_user_id and owner_user_id != current_user_id:
                continue
            if owner_user_id is None and current_user_id:
                with self._lock:
                    self._connection.execute(
                        "update sync_queue set owner_user_id=? where operation_id=?",
                        (current_user_id, row["operation_id"]),
                    )
                    self._connection.commit()
            try:
                payload = json.loads(row["payload"]) if row["payload"] else None
                if row["operation"] == "upsert":
                    self.supabase.rest_upsert(row["table_name"], payload)
                else:
                    self.supabase.rest_delete(row["table_name"], row["record_id"])
            except (SupabaseError, json.JSONDecodeError, sqlite3.Error):
                with self._lock:
                    self._connection.execute(
                        "update sync_queue set attempts=attempts+1, updated_at=? where operation_id=?",
                        (utc_now(), row["operation_id"]),
                    )
                    self._connection.commit()
                continue
            with self._lock:
                self._connection.execute(
                    "delete from sync_queue where operation_id=?",
                    (row["operation_id"],),
                )
                self._connection.commit()
            sent += 1
        return sent

    def pull(
        self,
        table_name: str,
        apply_remote: Callable[[dict[str, Any]], None],
    ) -> int:
        if self.supabase is None or not self.supabase.is_connected():
            return 0
        with self._lock:
            row = self._connection.execute(
                "select cursor, initial_done from sync_state where table_name=?",
                (table_name,),
            ).fetchone()
        cursor = row["cursor"] if row and row["cursor"] else None
        params: dict[str, str] = {"order": "updated_at.asc"}
        if cursor:
            params["updated_at"] = f"gt.{cursor}"
        try:
            records = self.supabase.rest_select(table_name, params=params)
        except SupabaseError as error:
            self._set_error(table_name, str(error))
            raise

        applied = 0
        latest = cursor
        for remote in records:
            record_id = str(remote["id"])
            remote_updated = str(remote.get("updated_at") or "")
            local = self._local_record(table_name, record_id)
            if remote.get("deleted_at"):
                local = self._local_record(table_name, record_id)
                apply_tombstone = True
                if local is not None:
                    local_payload = json.loads(local["payload"])
                    local_updated = str(local_payload.get("updated_at") or "")
                    if local_updated and remote_updated and local_updated > remote_updated:
                        apply_tombstone = False
                        self._record_conflict(
                            table_name,
                            record_id,
                            local_payload,
                            remote,
                            "Exclusão remota mais antiga que a alteração local.",
                        )
                if apply_tombstone:
                    apply_remote(remote)
                    with self._lock:
                        self._connection.execute(
                            "delete from local_records where table_name=? and record_id=?",
                            (table_name, record_id),
                        )
                        self._connection.commit()
                    applied += 1
            elif local is not None:
                local_payload = json.loads(local["payload"])
                local_updated = str(local_payload.get("updated_at") or "")
                if (
                    str(local_payload.get("status") or "").lower() == "done"
                    and str(remote.get("status") or "").lower() == "pending"
                ):
                    self._record_conflict(
                        table_name,
                        record_id,
                        local_payload,
                        remote,
                        "Registro local concluído protegido contra retorno para pendente.",
                    )
                    continue
                if remote_updated and local_updated and remote_updated > local_updated:
                    apply_remote(remote)
                    self._save_local_remote(table_name, record_id, remote)
                    applied += 1
                elif remote_updated and local_updated and remote_updated == local_updated:
                    if local_payload != remote:
                        self._record_conflict(
                            table_name,
                            record_id,
                            local_payload,
                            remote,
                            "Mesma versão com conteúdo diferente; conflito preservado.",
                        )
                    continue
                elif remote_updated and local_updated and remote_updated < local_updated:
                    self._record_conflict(
                        table_name,
                        record_id,
                        local_payload,
                        remote,
                        "Versão remota mais antiga que a versão local.",
                    )
                elif remote_updated:
                    apply_remote(remote)
                    self._save_local_remote(table_name, record_id, remote)
                    applied += 1
            else:
                apply_remote(remote)
                self._save_local_remote(table_name, record_id, remote)
                applied += 1
            if remote_updated and (latest is None or remote_updated > latest):
                latest = remote_updated


        with self._lock:
            self._connection.execute(
                """
                insert into sync_state (table_name, cursor, initial_done, last_success, last_error)
                values (?, ?, 1, ?, NULL)
                on conflict(table_name) do update set
                    cursor=excluded.cursor,
                    initial_done=1,
                    last_success=excluded.last_success,
                    last_error=NULL
                """,
                (table_name, latest, utc_now()),
            )
            self._connection.commit()
        return applied

    def synchronize(
        self,
        collections: dict[str, Callable[[dict[str, Any]], None]],
    ) -> dict[str, int]:
        sent = self.flush()
        received: dict[str, int] = {}
        for table_name, apply_remote in collections.items():
            received[table_name] = self.pull(table_name, apply_remote)
        return {"sent": sent, "received": sum(received.values())}

    def _local_record(self, table_name: str, record_id: str) -> sqlite3.Row | None:
        with self._lock:
            return self._connection.execute(
                "select payload, updated_at from local_records where table_name=? and record_id=?",
                (table_name, record_id),
            ).fetchone()

    def _save_local_remote(
        self,
        table_name: str,
        record_id: str,
        remote: dict[str, Any],
    ) -> None:
        with self._lock:
            self._connection.execute(
                """
                insert or replace into local_records
                    (table_name, record_id, payload, updated_at)
                values (?, ?, ?, ?)
                """,
                (
                    table_name,
                    record_id,
                    json.dumps(remote),
                    str(remote.get("updated_at") or utc_now()),
                ),
            )
            self._connection.commit()

    def _record_conflict(
        self,
        table_name: str,
        record_id: str,
        local_payload: dict[str, Any],
        remote_payload: dict[str, Any],
        reason: str,
    ) -> None:
        with self._lock:
            self._connection.execute(
                """
                insert into sync_conflicts
                    (table_name, record_id, local_payload, remote_payload, reason, created_at)
                values (?, ?, ?, ?, ?, ?)
                """,
                (
                    table_name,
                    record_id,
                    json.dumps(local_payload),
                    json.dumps(remote_payload),
                    reason,
                    utc_now(),
                ),
            )
            self._connection.commit()

    def _set_error(self, table_name: str, error: str) -> None:
        with self._lock:
            self._connection.execute(
                """
                insert into sync_state (table_name, cursor, initial_done, last_error)
                values (?, NULL, 0, ?)
                on conflict(table_name) do update set last_error=excluded.last_error
                """,
                (table_name, error),
            )
            self._connection.commit()
