"""O que o usuário está fazendo agora, para a Betty saber quando ficar quieta.

Tudo é detectado localmente, sem enviar nada para fora:
- tela bloqueada: ``LockedHint`` do logind;
- inatividade: horário da última atividade de teclado/mouse;
- jogando: processos de jogos (Steam/Proton/Wine/gamescope, binários em
  ``steamapps``) — detecta processos, não olha a tela;
- reunião: app de reunião aberto **e** microfone em uso (estado da captura em
  ``/proc/asound``). O microfone da própria Betty também conta como "em uso",
  por isso o app de reunião é obrigatório;
- poucos recursos: pressão de memória do gerenciador de funcionalidades.

``BETTY_CONTEXT_DETECTION=0`` desliga tudo (a Betty volta a não adiar nada).
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

CACHE_SECONDS = 5.0
IDLE_SECONDS = 10 * 60

GAME_PROCESSES = {"gamescope", "gamescope-wl", "wine64-preloader", "wine-preloader",
                  "lutris-wrapper", "heroic", "retroarch", "minecraft-launcher"}
GAME_CMDLINE_MARKERS = ("steamapps/common/", "SteamLaunch", "proton waitforexitandrun")
MEETING_PROCESSES = {"zoom", "zoom.real", "teams", "teams-for-linux", "webex", "skypeforlinux",
                     "slack", "jitsi-meet", "discord", "vesktop", "element-desktop"}
ZOOM_IN_CALL = {"cpthost"}  # o Zoom só cria este processo durante uma chamada


@dataclass
class Context:
    locked: bool = False
    idle: bool = False
    gaming: bool = False
    meeting: bool = False
    low_resources: str | None = None
    details: list[str] = field(default_factory=list)

    @property
    def should_stay_quiet(self) -> bool:
        """Não iniciar comentários, reclamações nem análises espontâneas."""
        return self.locked or self.gaming or self.meeting

    @property
    def should_not_speak(self) -> bool:
        """Avisos importantes vão por notificação/Discord em vez de voz."""
        return self.meeting or self.gaming or self.locked

    @property
    def reason(self) -> str:
        for flag, texto in ((self.meeting, "usuário em reunião"), (self.gaming, "usuário jogando"),
                            (self.locked, "tela bloqueada"), (self.idle, "usuário inativo")):
            if flag:
                return texto
        return self.low_resources or "livre"

    def describe(self) -> str:
        partes = [texto for flag, texto in (
            (self.locked, "tela bloqueada"), (self.idle, "inativo"),
            (self.gaming, "jogando"), (self.meeting, "em reunião"),
        ) if flag]
        if self.low_resources:
            partes.append(self.low_resources)
        return ", ".join(partes) or "usando o computador normalmente"


def enabled() -> bool:
    return os.environ.get("BETTY_CONTEXT_DETECTION", "1").strip().lower() not in {"0", "false", "nao", "não"}


def screen_locked() -> bool:
    session = os.environ.get("XDG_SESSION_ID", "auto")
    try:
        result = subprocess.run(
            ["loginctl", "show-session", session, "-p", "LockedHint", "--value"],
            capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.stdout.strip() == "yes"


def microphone_in_use(asound: Path = Path("/proc/asound")) -> bool:
    try:
        for status in asound.glob("card*/pcm*c/sub*/status"):
            if "RUNNING" in status.read_text():
                return True
    except OSError:
        pass
    return False


def _process_snapshot():
    from .sistema_operacional import list_processes

    return list_processes()


def detect_gaming(processes) -> str | None:
    for info in processes:
        if info.name.casefold() in GAME_PROCESSES:
            return info.name
        if any(marker in info.cmdline for marker in GAME_CMDLINE_MARKERS):
            return info.name
    return None


def detect_meeting(processes, mic_in_use) -> str | None:
    names = {info.name.casefold() for info in processes}
    if names & ZOOM_IN_CALL:
        return "zoom"
    app = next(iter(names & MEETING_PROCESSES), None)
    return app if app and mic_in_use() else None


def user_idle(seconds: float = IDLE_SECONDS) -> bool:
    try:
        from .skills.mouse_activity import activity_backend, mouse_active_within

        return bool(activity_backend()) and not mouse_active_within(seconds)
    except Exception:
        return False


_cache: tuple[float, Context] | None = None
_lock = threading.Lock()


def current_context(*, now=time.monotonic, use_cache: bool = True) -> Context:
    global _cache
    if not enabled():
        return Context()
    with _lock:
        if use_cache and _cache and now() - _cache[0] < CACHE_SECONDS:
            return _cache[1]
    contexto = Context()
    try:
        processes = _process_snapshot()
    except Exception:
        processes = []
    game = detect_gaming(processes)
    if game:
        contexto.gaming = True
        contexto.details.append(f"jogo: {game}")
    meeting = detect_meeting(processes, microphone_in_use)
    if meeting:
        contexto.meeting = True
        contexto.details.append(f"reunião: {meeting}")
    contexto.locked = screen_locked()
    contexto.idle = user_idle()
    try:
        from . import features

        contexto.low_resources = features.memory_pressure()
    except Exception:
        pass
    with _lock:
        _cache = (now(), contexto)
    return contexto


# Modo ausente: definido pelo /ausente do Discord ou "estou saindo".
_away_manual = False
AWAY_IDLE_SECONDS = 15 * 60


def set_away(value: bool) -> None:
    global _away_manual
    _away_manual = bool(value)


def is_away() -> bool:
    """Ausente por pedido explícito ou sem teclado/mouse há 15 minutos."""
    return _away_manual or (enabled() and user_idle(AWAY_IDLE_SECONDS))


def deliver(texto: str, *, speak, title: str = "Betty") -> str:
    """Entrega um aviso espontâneo respeitando o contexto.

    Devolve o canal usado: ``voz``, ``notificacao``, ``discord`` ou ``nenhum``.
    Ausente: o aviso vai para o Discord (se configurado) em vez de falar sozinha.
    """
    if is_away():
        try:
            from .skills.discordia import send_to_discord

            if send_to_discord(f"(você está ausente) {texto}"):
                return "discord"
        except Exception:
            pass
    contexto = current_context()
    if contexto.should_not_speak:
        from .sistema_operacional import notify

        return "notificacao" if notify(title, texto) else "nenhum"
    speak(texto)
    return "voz"
