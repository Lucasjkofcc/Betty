"""Configuração do avatar: padrões das variáveis ``BETTY_AVATAR_*`` + escolhas salvas.

As escolhas do usuário (comandos, menu do avatar, ``betty avatar``) ficam em
``<dados>/avatar/config.json`` e valem nas próximas sessões. Só as chaves
alteradas são salvas; o resto vem das variáveis de ambiente.

``status.json`` (mesma pasta) é escrito pelo serviço da Betty em execução e
lido pelo ``betty avatar status`` sem iniciar voz, TTS ou o restante.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

POSITIONS = ("inferior-direito", "inferior-esquerdo", "superior-direito", "superior-esquerdo", "centro")
START_MODES = ("visivel", "oculto")


@dataclass
class AvatarConfig:
    enabled: bool = True            # desativado = nenhum renderizador carregado
    visible: bool = True            # oculto = serviço pronto, janela escondida
    scale: float = 1.0
    opacity: float = 1.0
    position: str = "inferior-direito"   # canto pré-definido ou "x,y"
    max_fps: int = 12
    animations: bool = True         # respiração, flutuação e transições
    blink: bool = True
    talk_animation: bool = True
    assets: str = "placeholder"     # nome do conjunto ou caminho absoluto
    always_on_top: bool = True
    quiet: bool = False             # modo silencioso do avatar: imagem estática
    start: str = "visivel"          # como aparece ao iniciar a Betty

    def normalized(self) -> "AvatarConfig":
        self.scale = min(3.0, max(0.25, float(self.scale)))
        self.opacity = min(1.0, max(0.2, float(self.opacity)))
        self.max_fps = int(min(30, max(2, int(self.max_fps))))
        if self.start not in START_MODES:
            self.start = "visivel"
        if self.position not in POSITIONS and parse_xy(self.position) is None:
            self.position = "inferior-direito"
        return self

    def to_message(self) -> dict:
        return {"cmd": "config", **asdict(self)}


def parse_xy(value: str) -> tuple[int, int] | None:
    try:
        x, y = (int(float(part)) for part in str(value).split(","))
        return x, y
    except (ValueError, TypeError):
        return None


def _bool(raw: str, default: bool) -> bool:
    raw = (raw or "").strip().casefold()
    if not raw:
        return default
    return raw in {"1", "true", "sim", "on", "yes"}


def defaults(environ=None) -> AvatarConfig:
    env = os.environ if environ is None else environ
    config = AvatarConfig()
    config.enabled = _bool(env.get("BETTY_AVATAR_AUTOSTART", ""), True)
    for name, attr, cast in (("BETTY_AVATAR_SCALE", "scale", float),
                             ("BETTY_AVATAR_OPACITY", "opacity", float),
                             ("BETTY_AVATAR_FPS", "max_fps", int)):
        try:
            if env.get(name, "").strip():
                setattr(config, attr, cast(env[name]))
        except ValueError:
            pass
    config.position = env.get("BETTY_AVATAR_POSITION", "").strip() or config.position
    config.assets = env.get("BETTY_AVATAR_ASSETS", "").strip() or config.assets
    config.animations = _bool(env.get("BETTY_AVATAR_ANIMATIONS", ""), True)
    config.blink = _bool(env.get("BETTY_AVATAR_BLINK", ""), True)
    config.always_on_top = _bool(env.get("BETTY_AVATAR_TOPMOST", ""), True)
    config.quiet = _bool(env.get("BETTY_AVATAR_QUIET", ""), False)
    config.start = env.get("BETTY_AVATAR_START", "").strip().casefold() or config.start
    return config.normalized()


def avatar_dir() -> Path:
    from ..platform import betty_data_dir

    path = betty_data_dir() / "avatar"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return avatar_dir() / "config.json"


def status_path() -> Path:
    return avatar_dir() / "status.json"


def _saved() -> dict:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load() -> AvatarConfig:
    config = defaults()
    known = {f.name for f in fields(AvatarConfig)}
    for key, value in _saved().items():
        if key in known:
            setattr(config, key, value)
    try:
        return config.normalized()
    except (TypeError, ValueError):
        return defaults()  # arquivo corrompido: volta aos padrões sem quebrar


def save(**changes) -> AvatarConfig:
    """Guarda só as chaves alteradas (escrita atômica) e devolve a configuração final."""
    known = {f.name for f in fields(AvatarConfig)}
    unknown = set(changes) - known
    if unknown:
        raise ValueError(f"opção desconhecida: {', '.join(sorted(unknown))}")
    saved = _saved()
    saved.update(changes)
    config = AvatarConfig(**{**asdict(defaults()), **{k: v for k, v in saved.items() if k in known}})
    config.normalized()
    stored = {k: getattr(config, k) for k in saved if k in known}
    path = config_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return config


def config_mtime() -> float:
    try:
        return config_path().stat().st_mtime
    except OSError:
        return 0.0


# --- status (escrito pela Betty em execução) --------------------------------

def write_status(data: dict) -> None:
    data = {**data, "pid": os.getpid(), "atualizado": time.time()}
    try:
        tmp = status_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(status_path())
    except OSError:
        pass


def clear_status() -> None:
    try:
        status_path().unlink()
    except OSError:
        pass


def read_status(max_age: float = 15.0) -> dict | None:
    """Status da Betty em execução, ou None se ela não estiver rodando."""
    try:
        data = json.loads(status_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if time.time() - float(data.get("atualizado", 0)) > max_age:
        return None
    if os.name != "nt":  # no Windows, os.kill(pid, 0) encerraria o processo
        try:
            os.kill(int(data["pid"]), 0)
        except (OSError, KeyError, ValueError, TypeError):
            return None
    return data
