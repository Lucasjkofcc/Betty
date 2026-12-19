"""Detecta se o usuário mexeu no PC recentemente, sem depender de WM/DE.

Backends, em ordem de preferência:

1. ``evdev``: lê teclado e mouse direto do kernel (``input_activity``).
   Funciona em qualquer compositor; exige acesso a ``/dev/input``.
2. ``logind``: ``IdleSinceHint`` da sessão, quando o ambiente gráfico o publica.
3. ``hyprctl``: posição do cursor no Hyprland (legado).
4. ``pyautogui``: posição do cursor no Windows.
"""

import os
import subprocess
import sys
import threading
import time
from datetime import datetime

POLL_INTERVAL = 2
ACTIVE_WITHIN = 5 * 60

_last_position: tuple[int, int] | None = None
_last_movement: datetime | None = None
_backend: str | None = None
_lock = threading.Lock()


def mouse_active_within(
    seconds: int = ACTIVE_WITHIN,
    *,
    now: datetime | None = None,
) -> bool:
    current_time = datetime.now() if now is None else now

    with _lock:
        return (
            _last_movement is not None
            and (current_time - _last_movement).total_seconds() <= seconds
        )


def activity_backend() -> str | None:
    """Nome do backend em uso (para diagnóstico)."""
    with _lock:
        return _backend


def _set_activity(moment: datetime | None) -> None:
    global _last_movement
    with _lock:
        if moment is not None and (_last_movement is None or moment > _last_movement):
            _last_movement = moment


def _start_evdev():
    if not sys.platform.startswith("linux"):
        return None, "evdev só existe no Linux"
    from .input_activity import get_reader

    reader = get_reader()
    if reader.start():
        return reader, None
    return None, reader.error


def _logind_idle_since() -> datetime | None:
    """Retorna o último momento ativo segundo o logind, ou None se indisponível."""
    session = os.environ.get("XDG_SESSION_ID") or "auto"
    result = subprocess.run(
        ["loginctl", "show-session", session, "-p", "IdleHint", "-p", "IdleSinceHint"],
        capture_output=True,
        text=True,
        check=True,
        timeout=3,
    )
    values = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )
    since = int(values.get("IdleSinceHint", "0") or 0)
    if since <= 0:
        return None  # o ambiente não publica ociosidade
    if values.get("IdleHint") == "no":
        return datetime.now()
    return datetime.fromtimestamp(since / 1_000_000)


def _cursor_position() -> tuple[int, int]:
    if sys.platform.startswith("win"):
        import pyautogui

        x, y = pyautogui.position()
        return int(x), int(y)
    result = subprocess.run(
        ["hyprctl", "cursorpos"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=3,
    )
    x_text, y_text = result.stdout.strip().split(",", maxsplit=1)
    return int(x_text.strip()), int(y_text.strip())


def _poll_cursor() -> str | None:
    """Atualiza a atividade pelo cursor. Retorna mensagem de erro ou None."""
    global _last_position
    try:
        position = _cursor_position()
    except FileNotFoundError as error:
        return f"hyprctl não encontrado: {error}"
    except subprocess.CalledProcessError as error:
        return (error.stderr or "").strip() or str(error)
    except subprocess.TimeoutExpired as error:
        return f"hyprctl excedeu o tempo limite: {error}"
    except ValueError as error:
        return f"posição do cursor inválida: {error}"
    except Exception as error:
        return str(error)

    with _lock:
        previous = _last_position
        _last_position = position
    if previous is not None and previous != position:
        _set_activity(datetime.now())
    return None


def _poll_interval() -> float:
    try:
        from .. import features

        return features.interval("input_activity", POLL_INTERVAL) or POLL_INTERVAL
    except Exception:
        return POLL_INTERVAL


def _wait(stop_event, seconds) -> None:
    if stop_event is None:
        time.sleep(seconds)
    else:
        stop_event.wait(seconds)


def _choose_backend():
    """Escolhe o primeiro backend que funciona; retorna (nome, recurso, erros)."""
    errors = []
    if sys.platform.startswith("linux"):
        try:
            reader, error = _start_evdev()
        except Exception as exc:
            reader, error = None, str(exc)
        if reader is not None:
            return "evdev", reader, errors
        errors.append(f"evdev: {error}")
        try:
            if _logind_idle_since() is not None:
                return "logind", None, errors
            errors.append("logind: o ambiente gráfico não publica IdleSinceHint")
        except Exception as error:
            errors.append(f"logind: {error}")
        return "hyprctl", None, errors
    if sys.platform.startswith("win"):
        return "pyautogui", None, errors
    return None, None, [f"plataforma não suportada: {sys.platform}"]


def monitor_mouse_activity(stop_event: threading.Event | None = None) -> None:
    global _backend, _last_position, _last_movement

    backend, reader, errors = _choose_backend()
    with _lock:
        _backend = backend
    if backend is None:
        print(f"[Betty] Erro ao consultar movimento do mouse: {errors[0]}")
        return
    detail = f" ({'; '.join(errors)})" if errors else ""
    print(f"[Betty] Atividade do PC via {backend}{detail}.")

    last_error = None
    while stop_event is None or not stop_event.is_set():
        error_message = None
        if backend == "evdev":
            last = reader.last_activity
            if last is not None:
                _set_activity(datetime.fromtimestamp(last))
            if not reader.is_running():
                error_message = "leitor de entrada parou"
        elif backend == "logind":
            try:
                _set_activity(_logind_idle_since())
            except Exception as error:
                error_message = str(error)
        else:
            error_message = _poll_cursor()
            if error_message is not None:
                with _lock:
                    _last_position = None
                    _last_movement = None

        if error_message != last_error:
            if error_message is not None:
                print(f"[Betty] Erro ao consultar movimento do mouse: {error_message}")
            last_error = error_message

        _wait(stop_event, _poll_interval())
