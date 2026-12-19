"""Registro de skills, execução isolada e threads supervisionadas.

- ``@skill(...)`` declara nome, descrição e permissão de uma função.
- ``run_safely`` executa uma skill registrando duração e erro em log
  estruturado, sem deixar a exceção derrubar a Betty.
- ``safe_thread`` inicia uma thread de fundo que é reiniciada com backoff
  se cair por exceção (retorno normal encerra a thread).
"""

from __future__ import annotations

import functools
import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SAFE = "safe"            # leitura, sem efeito colateral relevante
CONFIRM = "confirm"      # altera o sistema; precisa de confirmação do usuário
OWNER_ONLY = "owner_only"  # só o dono (ex.: comandos remotos pelo Discord)

PERMISSIONS = (SAFE, CONFIRM, OWNER_ONLY)


@dataclass(frozen=True)
class SkillSpec:
    name: str
    func: Callable[..., Any]
    description: str = ""
    permission: str = SAFE
    category: str = "geral"
    examples: tuple[str, ...] = field(default_factory=tuple)


_REGISTRY: dict[str, SkillSpec] = {}
_registry_lock = threading.Lock()


def skill(
    name: str,
    *,
    description: str = "",
    permission: str = SAFE,
    category: str = "geral",
    examples: tuple[str, ...] = (),
):
    if permission not in PERMISSIONS:
        raise ValueError(f"permissão inválida: {permission}")

    def decorator(func):
        spec = SkillSpec(
            name=name,
            func=func,
            description=description or (func.__doc__ or "").strip().split("\n")[0],
            permission=permission,
            category=category,
            examples=tuple(examples),
        )
        with _registry_lock:
            _REGISTRY[name] = spec
        func.skill_spec = spec
        return func

    return decorator


def registered_skills() -> list[SkillSpec]:
    with _registry_lock:
        return sorted(_REGISTRY.values(), key=lambda spec: (spec.category, spec.name))


def get_skill(name: str) -> SkillSpec | None:
    with _registry_lock:
        return _REGISTRY.get(name)


class PermissionDenied(PermissionError):
    pass


def check_permission(spec: SkillSpec, *, origin: str, is_owner: bool, confirmed: bool) -> None:
    if spec.permission == OWNER_ONLY and not is_owner:
        raise PermissionDenied(f"'{spec.name}' só pode ser usada pelo dono.")
    if spec.permission == CONFIRM and not confirmed:
        raise PermissionDenied(f"'{spec.name}' precisa de confirmação.")
    if origin == "remote" and not is_owner and spec.permission != SAFE:
        raise PermissionDenied(f"'{spec.name}' não pode ser usada remotamente.")


def _log(event: str, *, level: int = logging.INFO, **fields) -> None:
    try:
        from ..app_logging import log_event
    except ImportError:
        return
    log_event(event, level=level, **fields)


def run_safely(
    name: str,
    func: Callable[..., Any],
    *args,
    origin: str = "local",
    default: Any = None,
    on_error: Callable[[BaseException], Any] | None = None,
    **kwargs,
):
    """Executa ``func`` registrando duração e falhas; nunca propaga Exception."""
    started = time.monotonic()
    try:
        result = func(*args, **kwargs)
    except Exception as error:
        duration = round(time.monotonic() - started, 3)
        _log(
            "skill_failed",
            level=logging.ERROR,
            skill=name,
            origin=origin,
            duration=duration,
            error=type(error).__name__,
            detail=str(error)[:300],
            traceback=traceback.format_exc(limit=6),
        )
        if on_error is not None:
            try:
                return on_error(error)
            except Exception:
                return default
        return default
    _log(
        "skill_completed",
        skill=name,
        origin=origin,
        duration=round(time.monotonic() - started, 3),
    )
    return result


def safe_wrapper(name: str, **options):
    """Decorador equivalente a ``run_safely``."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            return run_safely(name, func, *args, **options, **kwargs)

        return wrapper

    return decorator


SERVICES: dict[str, dict] = {}
_services_lock = threading.Lock()


def service_states() -> dict[str, dict]:
    """Estado de cada serviço supervisionado (para o doctor e o painel)."""
    with _services_lock:
        result = {}
        for name, info in SERVICES.items():
            thread = info.get("thread")
            state = info["state"]
            alive = getattr(thread, "is_alive", None)
            if state in ("rodando", "reiniciando") and callable(alive) and not alive():
                state = "morto"
            result[name] = {k: v for k, v in info.items() if k != "thread"} | {"state": state}
        return result


def safe_thread(
    target: Callable[..., Any],
    *,
    name: str,
    args: tuple = (),
    kwargs: dict | None = None,
    max_restarts: int = 5,
    initial_backoff: float = 2.0,
    max_backoff: float = 300.0,
    stop_event: threading.Event | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> threading.Thread:
    """Inicia ``target`` numa thread daemon reiniciada se lançar exceção."""
    kwargs = kwargs or {}
    info = {"state": "rodando", "failures": 0, "started": time.time(), "last_error": ""}

    def supervisor():
        failures = 0
        backoff = initial_backoff
        try:
            while stop_event is None or not stop_event.is_set():
                started = time.monotonic()
                try:
                    info["state"] = "rodando"
                    target(*args, **kwargs)
                    return  # terminou normalmente
                except Exception as error:
                    failures += 1
                    info["failures"] += 1
                    info["last_error"] = f"{type(error).__name__}: {error}"[:200]
                    _log(
                        "thread_crashed",
                        level=logging.ERROR,
                        thread=name,
                        failures=failures,
                        error=type(error).__name__,
                        detail=str(error)[:300],
                        traceback=traceback.format_exc(limit=6),
                    )
                    print(f"[Betty] Serviço '{name}' falhou ({type(error).__name__}: {error}).")
                    if time.monotonic() - started > max_backoff:
                        failures, backoff = 1, initial_backoff  # ficou estável por um tempo
                    if failures > max_restarts:
                        print(f"[Betty] Serviço '{name}' desativado após {max_restarts} reinícios.")
                        info["state"] = "desativado"
                        return
                    print(f"[Betty] Reiniciando '{name}' em {backoff:.0f}s.")
                    info["state"] = "reiniciando"
                    sleep(backoff)
                    backoff = min(backoff * 2, max_backoff)
        finally:
            if info["state"] != "desativado":
                info["state"] = "encerrado"

    thread = threading.Thread(target=supervisor, name=f"betty-{name}", daemon=True)
    info["thread"] = thread
    with _services_lock:
        SERVICES[name] = info
    thread.start()
    return thread
