"""O que o usuário está fazendo agora, para a Betty saber quando ficar quieta.

Tudo é detectado localmente, sem enviar nada para fora:
- tela bloqueada: ``LockedHint`` do logind;
- inatividade: horário da última atividade de teclado/mouse;
- jogando: processos de jogos (Steam/Proton/Wine/gamescope, binários em
  ``steamapps``) — detecta processos, não olha a tela;
- reunião: app de reunião aberto **e** microfone em uso (estado da captura em
  ``/proc/asound``). O microfone da própria Betty também conta como "em uso",
  por isso o app de reunião é obrigatório;
- chamada: Discord/WhatsApp com o microfone em uso (conta também como
  reunião para a Betty não falar por cima, mas a atividade diz "em chamada");
- programando: IDE/editor de código aberto (VS Code, JetBrains, Zed, Neovim...)
  com teclado/mouse em uso;
- vídeo/música: o que está tocando via MPRIS (``playerctl``): YouTube ou
  player de vídeo = assistindo vídeo; Spotify e outros = ouvindo música;
- poucos recursos: pressão de memória do gerenciador de funcionalidades.

``Context.activity`` resume tudo numa palavra: jogando, em reunião, em
chamada, assistindo vídeo, inativo, programando, ouvindo música, tela
bloqueada ou usando o computador.

``BETTY_CONTEXT_DETECTION=0`` desliga tudo (a Betty volta a não adiar nada).
"""

from __future__ import annotations

import os
import shutil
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
CALL_APPS = {"discord", "vesktop", "whatsapp", "whatsapp-for-linux", "zapzap"}
CODE_PROCESSES = {"code", "code-oss", "codium", "vscodium", "cursor", "zed", "zeditor", "idea",
                  "pycharm", "pycharm.sh", "webstorm", "clion", "goland", "rider", "rustrover",
                  "android-studio", "sublime_text", "subl", "kate", "gnome-builder", "kdevelop",
                  "geany", "lapce", "emacs", "nvim", "vim", "hx", "helix", "cosmic-edit"}
CODE_CMDLINE_MARKERS = ("jetbrains", "/code/code", "visual studio code")
VIDEO_PLAYERS = ("mpv", "vlc", "totem", "celluloid", "smplayer", "haruna", "kodi", "clapper")
_VIDEO_MARKERS = ("youtube.com", "youtu.be", "youtube", "twitch.tv", "netflix")
ZOOM_IN_CALL = {"cpthost"}  # o Zoom só cria este processo durante uma chamada


@dataclass
class Context:
    locked: bool = False
    idle: bool = False
    gaming: bool = False
    meeting: bool = False
    low_resources: str | None = None
    call: str | None = None          # app da chamada (discord, whatsapp)
    coding: str | None = None        # IDE/editor aberto
    media: str | None = None         # "video" | "musica"
    details: list[str] = field(default_factory=list)

    @property
    def activity(self) -> str:
        """O que o usuário está fazendo, numa expressão curta."""
        if self.locked:
            return "tela bloqueada"
        if self.meeting and not self.call:
            return "em reunião"
        if self.call:
            return "em chamada"
        if self.gaming:
            return "jogando"
        if self.media == "video":
            return "assistindo vídeo"
        if self.idle:
            return "inativo"
        if self.coding:
            return "programando"
        if self.media == "musica":
            return "ouvindo música"
        return "usando o computador"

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
        texto = self.activity
        if self.details:
            texto += f" ({', '.join(self.details)})"
        if self.low_resources:
            texto += f"; {self.low_resources}"
        return texto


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


def detect_coding(processes) -> str | None:
    for info in processes:
        name = info.name.casefold()
        if name in CODE_PROCESSES:
            return info.name
        cmdline = str(getattr(info, "cmdline", "")).casefold()
        if any(marker in cmdline for marker in CODE_CMDLINE_MARKERS):
            return info.name
    return None


def is_video(player: str, url: str, title: str) -> bool:
    """O que toca é vídeo (YouTube, player de vídeo)? Spotify/música não é."""
    player, url, title = player.casefold(), url.casefold(), title.casefold()
    if "spotify" in player:
        return False
    if any(marker in url or marker in title for marker in _VIDEO_MARKERS):
        return True
    return player.split(".")[0] in VIDEO_PLAYERS


def detect_media(run=subprocess.run, which=shutil.which) -> tuple[str | None, str]:
    """("video" | "musica" | None, player) do que está tocando agora (MPRIS)."""
    if not which("playerctl"):
        return None, ""
    template = "{{playerName}}\t{{status}}\t{{xesam:url}}\t{{xesam:title}}"
    try:
        result = run(["playerctl", "-a", "metadata", "--format", template],
                     capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    music = None
    for line in (result.stdout or "").splitlines():
        player, status, url, title = (line.split("\t") + ["", "", "", ""])[:4]
        if status != "Playing":
            continue
        if is_video(player, url, title):
            return "video", player
        music = music or player
    return ("musica", music) if music else (None, "")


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
        contexto.meeting = True  # chamada também: a Betty não fala por cima
        if meeting.casefold() in CALL_APPS:
            contexto.call = meeting
            contexto.details.append(f"chamada: {meeting}")
        else:
            contexto.details.append(f"reunião: {meeting}")
    coding = detect_coding(processes)
    if coding:
        contexto.coding = coding
        contexto.details.append(f"editor: {coding}")
    try:
        media, player = detect_media()
    except Exception:
        media, player = None, ""
    if media:
        contexto.media = media
        contexto.details.append(f"{'vídeo' if media == 'video' else 'música'}: {player}")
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
