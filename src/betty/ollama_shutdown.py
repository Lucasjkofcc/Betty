import os
import subprocess
import threading
import time
from urllib.parse import urlparse


_managed_processes: list[object] = []
_lock = threading.Lock()


def register_managed_process(process: object) -> None:
    with _lock:
        if process not in _managed_processes:
            _managed_processes.append(process)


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
    for process in processes:
        poll = getattr(process, "poll", None)
        terminate = getattr(process, "terminate", None)
        wait = getattr(process, "wait", None)
        kill = getattr(process, "kill", None)
        if poll is None or poll() is not None:
            continue
        if terminate is not None:
            terminate()
        try:
            if wait is not None:
                wait(timeout=max(0.0, timeout))
        except subprocess.TimeoutExpired:
            if kill is not None:
                kill()
                try:
                    if wait is not None:
                        wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    stopped = False
        except OSError:
            stopped = False

    with _lock:
        _managed_processes[:] = [
            process
            for process in processes
            if getattr(process, "poll", lambda: None)() is None
        ]
    return stopped
