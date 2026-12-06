import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


_managed_processes: list[object] = []
_managed_identity: dict[int, tuple[int, Any]] = {}
_lock = threading.Lock()
_start_lock = threading.Lock()
_last_start_attempt = 0.0


def register_managed_process(process: object) -> None:
    with _lock:
        if process not in _managed_processes:
            _managed_processes.append(process)
            pid = getattr(process, "pid", None)
            pid = pid if isinstance(pid, int) and pid > 0 else None
            identity = _process_identity(pid) if pid is not None else None
            if pid is not None:
                _managed_identity[id(process)] = (pid, identity)
            else:
                _managed_identity.pop(id(process), None)


def _process_identity(pid: int) -> tuple[str, str] | str | None:
    try:
        import psutil
        process = psutil.Process(pid)
        return ("psutil", str(process.create_time()))
    except Exception:
        pass
    stat = Path(f"/proc/{pid}/stat")
    try:
        content = stat.read_text(encoding="utf-8")
        closing = content.rfind(")")
        fields = content[closing + 2:].split()
        start_ticks = fields[19] if len(fields) > 19 else None
        return ("linux-start-time", str(start_ticks))
    except (OSError, ValueError, IndexError):
        return None


def _same_managed_process(process: object) -> bool:
    key = id(process)
    with _lock:
        record = _managed_identity.get(key)
    pid = getattr(process, "pid", None)
    pid = pid if isinstance(pid, int) and pid > 0 else None
    if record is None:
        # Mock/process objects without a real PID are only trusted in tests.
        return pid is None
    registered_pid, registered_identity = record
    if pid != registered_pid:
        return False
    if registered_identity is None:
        return False
    return _process_identity(registered_pid) == registered_identity


def unregister_managed_process(process: object) -> None:
    with _lock:
        if process in _managed_processes:
            _managed_processes.remove(process)
        _managed_identity.pop(id(process), None)


def is_local_configured_host() -> bool:
    host = (
        os.environ.get("BETTY_OLLAMA_HOST")
        or os.environ.get("OLLAMA_HOST")
        or "http://127.0.0.1:11434"
    )
    parsed = urlparse(host)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return False
    return parsed.scheme in {"http", "https"}


def shutdown_managed_ollama(timeout: float = 5.0) -> bool:
    if not is_local_configured_host():
        return True

    with _lock:
        processes = list(_managed_processes)
    if not processes:
        return True

    stopped = True
    deadline = time.monotonic() + max(0.0, timeout)
    for process in processes:
        poll = getattr(process, "poll", None)
        terminate = getattr(process, "terminate", None)
        wait = getattr(process, "wait", None)
        kill = getattr(process, "kill", None)
        if poll is None or poll() is not None:
            unregister_managed_process(process)
            continue
        if not _same_managed_process(process):
            unregister_managed_process(process)
            stopped = False
            continue
        if terminate is not None:
            try:
                terminate()
            except (OSError, subprocess.SubprocessError) as error:
                print(f"[Betty Ollama] Falha no encerramento gracioso: {error}")
                stopped = False
                if _same_managed_process(process) and kill is not None:
                    try:
                        kill()
                        if wait is not None:
                            wait(timeout=max(0.0, deadline - time.monotonic()))
                    except (OSError, subprocess.TimeoutExpired, subprocess.SubprocessError):
                        stopped = False
        try:
            if wait is not None:
                wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                stopped = False
            elif _same_managed_process(process):
                if kill is not None:
                    try:
                        kill()
                        if wait is not None:
                            wait(timeout=max(0.0, deadline - time.monotonic()))
                    except (OSError, subprocess.TimeoutExpired, subprocess.SubprocessError):
                        stopped = False
        except (OSError, subprocess.SubprocessError):
            stopped = False
        poll = getattr(process, "poll", None)
        if poll is None or poll() is not None:
            unregister_managed_process(process)
    return stopped


def _server_reachable(timeout: float = 0.4) -> bool:
    host = (
        os.environ.get("BETTY_OLLAMA_HOST")
        or os.environ.get("OLLAMA_HOST")
        or "http://127.0.0.1:11434"
    )
    if not is_local_configured_host():
        return True
    try:
        import httpx
        response = httpx.get(host.rstrip("/") + "/api/tags", timeout=timeout)
        return response.status_code < 500
    except Exception:
        return False


def ensure_managed_ollama() -> bool:
    """Start Ollama only when explicitly requested and no server is reachable."""
    if not is_local_configured_host():
        return False
    if _server_reachable():
        return False
    if os.environ.get("BETTY_START_OLLAMA", "0").casefold() not in {
        "1", "true", "yes", "on",
    }:
        return False
    binary = os.environ.get("OLLAMA_BINARY") or shutil.which("ollama")
    if not binary:
        return False
    global _last_start_attempt
    with _start_lock:
        now = time.monotonic()
        if now - _last_start_attempt < 2:
            return False
        _last_start_attempt = now
        try:
            process = subprocess.Popen(
                [binary, "serve"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=(os.name != "nt"),
            )
        except (OSError, subprocess.SubprocessError):
            return False
        register_managed_process(process)
        return True
