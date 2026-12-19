"""Atividades autônomas quando o usuário fica parado (sem mouse e teclado).

Depois de ``BETTY_IDLE_AUTONOMY_MINUTES`` (padrão 15) sem atividade, a
Betty pede uma atividade ao gerenciador de autonomia que já existe
(``skills/autonomy.py``: pesquisas, estudo, projetos demonstrativos), uma por
período de ausência. Quando o usuário volta a mexer no PC, a atividade é
interrompida.

Regras do dono:
- pode: jogando, em chamada do Discord, com o WhatsApp aberto, ouvindo Spotify
  (ou outra música);
- não pode: em reunião (Zoom, Teams, Meet, Slack...) ou vendo YouTube/vídeo
  (dá para assistir sem mexer no mouse).
Também não dispara com ``BETTY_IDLE_AUTONOMY_ENABLED=0``, com a autonomia
pausada/desligada pelo usuário, no limite diário de atividades, com pouca
memória ou sem detecção de atividade (sem evdev/logind/cursor).

A inatividade vem de ``skills/mouse_activity`` (teclado e mouse via evdev,
ou o "idle" do logind; só mouse no modo de consulta do cursor).
"""

from __future__ import annotations

import os
import threading
import time

CHECK_SECONDS = 30
OWNER = "ocioso"


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return env.get("BETTY_IDLE_AUTONOMY_ENABLED", "1").strip().casefold() not in {"0", "false", "no", "off", "nao"}


def idle_minutes(environ=None) -> float:
    env = os.environ if environ is None else environ
    try:
        return max(1.0, min(24 * 60.0, float(env.get("BETTY_IDLE_AUTONOMY_MINUTES", "15"))))
    except ValueError:
        return 15.0


def video_playing() -> bool:
    """YouTube/vídeo tocando agora (detecção do ``contexto``)."""
    from .contexto import detect_media

    return detect_media()[0] == "video"


def meeting_blocks(ctx) -> str | None:
    """Reunião bloqueia; chamada do Discord/WhatsApp e jogo não (regra do dono)."""
    if getattr(ctx, "meeting", False) and not getattr(ctx, "call", None):
        return "usuário em reunião"
    return None


class IdleAutonomy:
    def __init__(self, get_manager, *, active_within=None, backend=None, context=None,
                 media=video_playing, environ=None, clock=time.monotonic):
        self.get_manager = get_manager
        self._active_within = active_within
        self._backend = backend
        self._context = context
        self.media = media
        self.environ = environ
        self.clock = clock
        self.triggered = False
        self.state = "aguardando"
        self.last_trigger = None

    # -- fontes (injetáveis nos testes) --
    def active_within(self, seconds: float) -> bool:
        if self._active_within is not None:
            return self._active_within(seconds)
        from .skills.mouse_activity import mouse_active_within

        return mouse_active_within(seconds)

    def backend(self) -> str | None:
        if self._backend is not None:
            return self._backend()
        from .skills.mouse_activity import activity_backend

        return activity_backend()

    def context(self):
        if self._context is not None:
            return self._context()
        from .contexto import current_context

        return current_context()

    # -- decisão --
    def blocked_reason(self, manager) -> str | None:
        status = manager.status()
        if status.get("paused"):
            return "autonomia pausada"
        if getattr(manager, "_disabled_by_user", False):
            return "autonomia desligada pelo usuário"
        if status.get("active"):
            return "já há uma atividade em andamento"
        try:
            if manager._daily_limit_reached():
                return "limite diário de atividades atingido"
        except Exception:
            pass
        try:
            ctx = self.context()
            meeting = meeting_blocks(ctx)  # jogo não bloqueia (regra do dono)
            if meeting:
                return meeting
            if ctx.low_resources:
                return ctx.low_resources
        except Exception:
            pass
        if self.media():
            return "vendo YouTube/vídeo"
        try:
            from . import features

            if not features.should_run("autonomy"):
                return "autonomia pausada pelo perfil de recursos"
        except Exception:
            pass
        return None

    def check(self) -> str:
        """Uma verificação; devolve o estado (para status e testes)."""
        if not enabled(self.environ):
            self.state = "desligada (BETTY_IDLE_AUTONOMY_ENABLED=0)"
            return self.state
        if not self.backend():
            self.state = "sem detecção de teclado/mouse"
            return self.state
        manager = self.get_manager()
        if manager is None:
            self.state = "autonomia indisponível"
            return self.state
        idle_seconds = idle_minutes(self.environ) * 60
        if self.active_within(idle_seconds):
            if self.triggered:
                active = (manager.status() or {}).get("active")
                if active:
                    manager.interrupt()  # o usuário voltou: para o que estava fazendo
                self.triggered = False
            self.state = "usuário ativo"
            return self.state
        if self.triggered:
            self.state = "atividade de ausência já feita neste período"
            return self.state
        reason = self.blocked_reason(manager)
        if reason:
            self.state = f"ocioso, mas adiado: {reason}"
            return self.state
        manager.request_activity(owner=OWNER)
        self.triggered = True
        self.last_trigger = self.clock()
        self.state = "atividade iniciada por inatividade"
        try:
            from .app_logging import log_event

            log_event("idle_autonomy_triggered", minutes=idle_minutes(self.environ))
        except Exception:
            pass
        print(f"[Betty Autonomy] Você está há {idle_minutes(self.environ):.0f} min sem mexer no PC; "
              "vou estudar um pouco.")
        return self.state

    def run(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            try:
                self.check()
            except Exception as error:  # nunca derruba a Betty
                self.state = f"erro: {type(error).__name__}"
            stop_event.wait(CHECK_SECONDS)


_service: IdleAutonomy | None = None


def get_service(get_manager=None) -> IdleAutonomy | None:
    global _service
    if _service is None and get_manager is not None:
        _service = IdleAutonomy(get_manager)
    return _service
