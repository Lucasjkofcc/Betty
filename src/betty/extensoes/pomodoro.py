"""Plugin de exemplo: Pomodoro.

"pomodoro", "pomodoro de 50 minutos", "para o pomodoro", "como está o pomodoro".
Mostra o formato de plugin: metadados, comando por frase, tipo de etapa para
o motor de tarefas e ciclo de vida (start/stop). O aviso do fim respeita o
contexto (em reunião ou jogo vira notificação em vez de voz).
"""

from __future__ import annotations

import re
import threading
import time

from ..plugins import Plugin

_lock = threading.Lock()
_state = {"ends_at": None, "minutes": 0}
_wake = threading.Event()


def _start_timer(minutes: float) -> float:
    with _lock:
        _state["ends_at"] = time.monotonic() + minutes * 60
        _state["minutes"] = minutes
    _wake.set()
    return minutes


def remaining() -> float | None:
    with _lock:
        ends_at = _state["ends_at"]
    return None if ends_at is None else max(0.0, ends_at - time.monotonic())


def text_handler(b, comando, normalized):
    if "pomodoro" not in normalized:
        return False
    if re.search(r"\b(?:para|pare|cancela|cancele)\b", normalized):
        with _lock:
            ativo = _state["ends_at"] is not None
            _state["ends_at"] = None
        b.responder("Pomodoro cancelado." if ativo else "Não há pomodoro rodando.", personalizar=False)
        return True
    if re.search(r"\b(?:como|quanto|status)\b", normalized):
        resto = remaining()
        b.responder(f"Faltam {resto / 60:.0f} minutos." if resto is not None
                    else "Não há pomodoro rodando.", personalizar=False)
        return True
    match = re.search(r"(\d{1,3})\s*min", normalized)
    minutos = _start_timer(float(match.group(1)) if match else 25)
    b.responder(f"Pomodoro de {minutos:g} minuto{'s' if minutos != 1 else ''} começou. Eu aviso no fim.", personalizar=False)
    return True


def run(stop_event: threading.Event):
    from ..commands import app
    from ..contexto import deliver

    while not stop_event.is_set():
        resto = remaining()
        if resto is not None and resto <= 0:
            with _lock:
                minutos, _state["ends_at"] = _state["minutes"], None
            mensagem = f"Fim do pomodoro de {minutos:g} minuto{'s' if minutos != 1 else ''}. Levanta e estica as pernas, eu diria."
            print(f"[Betty Pomodoro] {mensagem}")
            deliver(mensagem, speak=app().speak, title="Pomodoro")
            continue
        _wake.wait(min(30.0, resto) if resto is not None else 30.0)
        _wake.clear()


def stop():
    with _lock:
        _state["ends_at"] = None
    _wake.set()


def _step_kinds():
    from ..tarefas import StepKind

    def run_step(params, inputs=()):
        return _start_timer(float(params.get("minutos", 25)))

    return [StepKind("pomodoro", "inicia um pomodoro (minutos)", run_step,
                     lambda params, result: remaining() is not None, params=("minutos",))]


PLUGIN = Plugin(
    name="pomodoro",
    version="1.0.0",
    description="temporizador Pomodoro com aviso que respeita o contexto",
    text_handler=text_handler,
    step_kinds=_step_kinds(),
    start=run,
    stop=stop,
    commands_help=("pomodoro [de N minutos]", "para o pomodoro", "como está o pomodoro"),
)
