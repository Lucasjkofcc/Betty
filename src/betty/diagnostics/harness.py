"""Processo isolado que liga só os serviços pedidos, para medir o custo de cada um.

Uso interno de ``betty profile``. Roda com diretório de trabalho e
``BETTY_DATA_DIR`` temporários, então não lê nem altera a memória, a agenda
ou a sincronização reais do usuário. Não fala, não conecta ao Discord e não
sincroniza com o Supabase.

    python -m betty.diagnostics.harness --features attention,reminders --seconds 20
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time


def _noop(*_args, **_kwargs):
    return None


def _silence_speech() -> None:
    """Impede qualquer fala durante a medição."""
    try:
        from ..skills import tts

        tts.speak = _noop
    except Exception:
        pass
    try:
        from ..skills import tts_proxy

        tts_proxy.speak = _noop
    except Exception:
        pass


def _start(name: str, target, *args, **kwargs) -> threading.Thread:
    thread = threading.Thread(target=target, args=args, kwargs=kwargs, name=f"betty-{name}", daemon=True)
    thread.start()
    return thread


def feature_core(stop):
    """Laço principal equivalente ao main(): verifica filas de comandos."""
    import queue

    from ..skills import registry  # noqa: F401  (custo de import da base)

    # 0,5 s = laço atual da Betty (antes era 0,1 s; ver relatório)
    poll = float(os.environ.get("BETTY_MAIN_POLL_SECONDS", "0.5"))
    commands: queue.Queue = queue.Queue()

    def loop():
        while not stop.is_set():
            try:
                commands.get(timeout=poll)
            except queue.Empty:
                pass

    _start("main-loop", loop)


def feature_attention(stop):
    from ..skills.attention import monitor_attention
    from ..skills.mouse_activity import mouse_active_within

    _start("attention", monitor_attention, lambda: False, mouse_active_within, lambda: True)


def feature_reminders(stop):
    from ..skills.agenda import monitor_reminders

    _start("reminders", monitor_reminders, lambda: False, _noop)


def feature_input_activity(stop):
    from ..skills.mouse_activity import monitor_mouse_activity

    _start("input-activity", monitor_mouse_activity, stop)


def feature_typing(stop):
    os.environ["BETTY_TYPING_MONITOR"] = "1"
    from ..skills.typing.monitor import monitor_typing

    _start("typing", monitor_typing)


def feature_app_index(stop):
    from ..skills.application_index import initialize_application_index

    _start("app-index-init", initialize_application_index)


def feature_resource_monitor(stop):
    from ..resource_monitor import ResourceMonitor

    monitor = ResourceMonitor(announce=_noop, shutdown=_noop)
    monitor.start()
    if not monitor.available:
        print(f"[harness] resource_monitor indisponível: {monitor.error}", file=sys.stderr)


def feature_ollama_health(stop):
    from ..health import ollama_models

    def loop():
        while not stop.is_set():
            ollama_models(timeout=3)
            stop.wait(60)

    _start("ollama-health", loop)


def feature_battery(stop):
    from ..skills.battery import battery_check, has_battery

    available = has_battery()

    def loop():
        while not stop.is_set():
            if available:
                battery_check()
            stop.wait(40)

    _start("monitor", loop)


def feature_facial_check(stop):
    from ..skills.facial_check import facial_check

    _start("facial-check", facial_check)


def feature_discord_import(stop):
    """Só o custo de memória de carregar discord.py (não conecta)."""
    import discord  # noqa: F401


def feature_memory_store(stop):
    from ..memory_store import MemoryStore

    store = MemoryStore()
    store.remember("semantic", "teste de diagnóstico")
    store.recall("diagnóstico")


FEATURES = {
    name.removeprefix("feature_"): func
    for name, func in globals().items()
    if name.startswith("feature_")
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", default="core")
    parser.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args(argv)

    started = time.monotonic()
    stop = threading.Event()
    _silence_speech()
    failed = []
    for name in [f for f in args.features.split(",") if f]:
        func = FEATURES.get(name)
        if func is None:
            failed.append(f"{name}: desconhecida")
            continue
        try:
            func(stop)
        except Exception as error:
            failed.append(f"{name}: {type(error).__name__}: {error}")
    ready = time.monotonic() - started
    print(f"READY {ready:.3f}", flush=True)
    for item in failed:
        print(f"FAILED {item}", flush=True)
    stop.wait(args.seconds)
    stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
