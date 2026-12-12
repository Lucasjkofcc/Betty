import json
import os
import tempfile
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path


AGENDA_FILE = Path("agenda.json")
RECURRENCES = {"once", "daily", "weekly"}
_lock = threading.RLock()


def _local_time(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _read_reminders() -> list[dict]:
    try:
        with AGENDA_FILE.open(encoding="utf-8") as file:
            reminders = json.load(file)
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Não foi possível ler a agenda: {error}") from error

    if not isinstance(reminders, list):
        raise ValueError("O arquivo da agenda precisa conter uma lista.")

    migrated = False
    for reminder in reminders:
        if not isinstance(reminder, dict):
            raise ValueError("A agenda contém um lembrete inválido.")
        if (
            not isinstance(reminder.get("title"), str)
            or not isinstance(reminder.get("due_at"), str)
            or not isinstance(reminder.get("recurrence"), str)
            or reminder.get("recurrence") not in RECURRENCES
            or not isinstance(reminder.get("status"), str)
            or reminder.get("status") not in {"pending", "done"}
            or "notified_at" not in reminder
        ):
            raise ValueError("A agenda contém um lembrete inválido.")
        if not isinstance(reminder.get("id"), (int, str)):
            raise ValueError("A agenda contém um lembrete inválido.")
        if isinstance(reminder["id"], int) and "uuid" not in reminder:
            reminder["uuid"] = str(uuid.uuid4())
            reminder["legacy_id"] = reminder["id"]
            migrated = True
        elif isinstance(reminder["id"], str) and "uuid" not in reminder:
            reminder["uuid"] = reminder["id"]
            migrated = True
        reminder.setdefault("uuid", str(uuid.uuid4()))
        reminder.setdefault("legacy_id", reminder["id"] if isinstance(reminder["id"], int) else None)
        reminder.setdefault("updated_at", datetime.now().astimezone().isoformat())
        reminder.setdefault("origin_device_id", "")
        reminder.setdefault("deleted_at", None)
        due_at = datetime.fromisoformat(reminder["due_at"])
        local_due_at = _local_time(due_at).isoformat(timespec="minutes")
        if reminder["due_at"] != local_due_at:
            reminder["due_at"] = local_due_at
            migrated = True
        if reminder.get("notified_at") is not None:
            if not isinstance(reminder["notified_at"], str):
                raise ValueError("A agenda contém um lembrete inválido.")
            notified_at = datetime.fromisoformat(reminder["notified_at"])
            local_notified_at = _local_time(notified_at).isoformat(timespec="minutes")
            if reminder["notified_at"] != local_notified_at:
                reminder["notified_at"] = local_notified_at
                migrated = True

    if migrated:
        _write_reminders(reminders)

    return reminders


def _write_reminders(reminders: list[dict]) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=AGENDA_FILE.parent,
            prefix=f".{AGENDA_FILE.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = Path(file.name)
            json.dump(reminders, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temporary_path, AGENDA_FILE)
    except OSError as error:
        raise RuntimeError(f"Não foi possível salvar a agenda: {error}") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _enqueue_reminder(reminder: dict, *, deleted: bool = False) -> None:
    try:
        from ..sync_service import enqueue_delete, enqueue_upsert
        if deleted:
            enqueue_delete("betty_agenda", str(reminder["uuid"]))
            return
        due_at = reminder["due_at"]
        notified_at = reminder.get("notified_at")
        record = {
            "id": str(reminder["uuid"]),
            "legacy_id": reminder.get("legacy_id"),
            "title": reminder["title"],
            "due_at": due_at,
            "recurrence": reminder["recurrence"],
            "status": reminder["status"],
            "notified_at": notified_at,
            "updated_at": reminder["updated_at"],
            "origin_device_id": reminder.get("origin_device_id", ""),
            "deleted_at": reminder.get("deleted_at"),
        }
        enqueue_upsert("betty_agenda", str(reminder["uuid"]), record)
    except (OSError, RuntimeError, ValueError):
        pass


def create_reminder(
    due_at: str,
    recurrence: str,
    title: str,
    *,
    now: datetime | None = None,
) -> dict:
    try:
        due = datetime.fromisoformat(due_at)
    except ValueError as error:
        raise ValueError("A data e o horário do lembrete são inválidos.") from error

    if now is not None and now.tzinfo is not None:
        # A caller-provided ``now`` is authoritative for deterministic
        # scheduling (including tests). Compare calendar wall times in that
        # timezone instead of converting them to the runner's timezone.
        if due.tzinfo is not None:
            due = due.astimezone(now.tzinfo).replace(tzinfo=None)
        else:
            due = due.replace(tzinfo=None)
    else:
        due = _local_time(due)
    if not isinstance(recurrence, str) or recurrence not in RECURRENCES:
        raise ValueError("A recorrência deve ser única, diária ou semanal.")
    if not title.strip():
        raise ValueError("O lembrete precisa ter uma descrição.")
    current_time = (
        datetime.now()
        if now is None
        else now.replace(tzinfo=None)
        if now.tzinfo is not None
        else now
    )
    if due <= current_time:
        raise ValueError("A data e o horário precisam estar no futuro.")

    with _lock:
        reminders = _read_reminders()
        legacy_ids = [
            item["legacy_id"]
            for item in reminders
            if isinstance(item.get("legacy_id"), int)
        ]
        reminder = {
            "id": str(uuid.uuid4()),
            "legacy_id": max(legacy_ids, default=0) + 1,
            "uuid": str(uuid.uuid4()),
            "title": title.strip(),
            "due_at": due.isoformat(timespec="minutes"),
            "recurrence": recurrence,
            "status": "pending",
            "notified_at": None,
            "updated_at": datetime.now().astimezone().isoformat(),
            "origin_device_id": "",
            "deleted_at": None,
        }
        reminder["id"] = reminder["uuid"]
        reminders.append(reminder)
        _write_reminders(reminders)
    _enqueue_reminder(reminder)
    return reminder.copy()


def list_pending_reminders() -> list[dict]:
    with _lock:
        reminders = [
            reminder.copy()
            for reminder in _read_reminders()
            if reminder["status"] == "pending"
        ]
    return sorted(reminders, key=lambda reminder: reminder["due_at"])


def list_today_reminders(*, now: datetime | None = None) -> list[dict]:
    current_time = datetime.now() if now is None else _local_time(now)
    today = current_time.date()
    with _lock:
        reminders = []
        for reminder in _read_reminders():
            if reminder["status"] != "pending":
                continue
            due_today = datetime.fromisoformat(reminder["due_at"]).date() == today
            notified_today = (
                reminder["notified_at"] is not None
                and datetime.fromisoformat(reminder["notified_at"]).date() == today
            )
            if due_today or notified_today:
                reminders.append(reminder.copy())
    return sorted(
        reminders,
        key=lambda reminder: (
            reminder["due_at"]
            if datetime.fromisoformat(reminder["due_at"]).date() == today
            else reminder["notified_at"]
        ),
    )


def _matches_reminder_id(reminder: dict, reminder_id: int | str) -> bool:
    if isinstance(reminder_id, int):
        return reminder.get("legacy_id") == reminder_id or reminder.get("id") == reminder_id
    identifier = str(reminder_id).strip()
    return (
        reminder.get("id") == identifier
        or reminder.get("uuid") == identifier
        or str(reminder.get("legacy_id")) == identifier
    )


def complete_reminder(reminder_id: int | str) -> bool:
    with _lock:
        reminders = _read_reminders()
        for reminder in reminders:
            if _matches_reminder_id(reminder, reminder_id) and reminder["status"] == "pending":
                reminder["status"] = "done"
                reminder["updated_at"] = datetime.now().astimezone().isoformat()
                _write_reminders(reminders)
                _enqueue_reminder(reminder)
                return True
    return False


def delete_reminder(reminder_id: int | str) -> bool:
    with _lock:
        reminders = _read_reminders()
        for reminder in reminders:
            if _matches_reminder_id(reminder, reminder_id):
                reminder["deleted_at"] = datetime.now().astimezone().isoformat()
                reminder["status"] = "done"
                reminder["updated_at"] = datetime.now().astimezone().isoformat()
                _write_reminders(reminders)
                _enqueue_reminder(reminder, deleted=True)
                return True
    return False


def update_reminder(
    reminder_id: int | str,
    *,
    title: str | None = None,
    due_at: str | None = None,
    recurrence: str | None = None,
) -> dict | None:
    with _lock:
        reminders = _read_reminders()
        for reminder in reminders:
            if not _matches_reminder_id(reminder, reminder_id):
                continue
            if title is not None:
                if not title.strip():
                    raise ValueError("A descrição do lembrete não pode ficar vazia.")
                reminder["title"] = title.strip()
            if due_at is not None:
                due = datetime.fromisoformat(due_at)
                reminder["due_at"] = _local_time(due).isoformat(timespec="minutes")
            if recurrence is not None:
                if recurrence not in RECURRENCES:
                    raise ValueError("A recorrência deve ser única, diária ou semanal.")
                reminder["recurrence"] = recurrence
            reminder["updated_at"] = datetime.now().astimezone().isoformat()
            _write_reminders(reminders)
            _enqueue_reminder(reminder)
            return reminder.copy()
    return None


def due_reminders(*, now: datetime | None = None) -> list[dict]:
    current_time = datetime.now() if now is None else _local_time(now)
    with _lock:
        return [
            reminder.copy()
            for reminder in _read_reminders()
            if reminder["status"] == "pending"
            and datetime.fromisoformat(reminder["due_at"]) <= current_time
            and reminder["notified_at"] != reminder["due_at"]
        ]


def mark_reminder_notified(
    reminder_id: int | str,
    due_at: str,
    *,
    now: datetime | None = None,
) -> None:
    with _lock:
        reminders = _read_reminders()
        for reminder in reminders:
            if (
                not _matches_reminder_id(reminder, reminder_id)
                or reminder["status"] != "pending"
                or reminder["due_at"] != due_at
            ):
                continue

            reminder["notified_at"] = due_at
            if reminder["recurrence"] == "once":
                reminder["status"] = "done"
            else:
                interval = (
                    timedelta(days=1)
                    if reminder["recurrence"] == "daily"
                    else timedelta(weeks=1)
                )
                previous_due = datetime.fromisoformat(due_at)
                current_time = datetime.now() if now is None else _local_time(now)
                missed_occurrences = (current_time - previous_due) // interval + 1
                next_due = previous_due + interval * missed_occurrences
                reminder["due_at"] = next_due.isoformat(timespec="minutes")
            reminder["updated_at"] = datetime.now().astimezone().isoformat()
            _write_reminders(reminders)
            _enqueue_reminder(reminder)
            return


def monitor_reminders(
    is_busy: Callable[[], bool],
    notify: Callable[[list[dict]], None],
    *,
    interval: int = 15,
) -> None:
    import time

    while True:
        if not is_busy():
            try:
                reminders = due_reminders()
                if reminders:
                    for reminder in reminders:
                        mark_reminder_notified(
                            reminder["id"],
                            reminder["due_at"],
                        )
                    notify(reminders)
            except (OSError, RuntimeError, ValueError) as error:
                print(f"[Betty] Não foi possível processar a agenda: {error}")
        time.sleep(interval)
