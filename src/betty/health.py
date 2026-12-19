"""Verificações de saúde da Betty (usadas por ``betty doctor``, Discord e alertas).

Cada verificação retorna um ``Check`` e nunca lança exceção.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

OK = "ok"
WARN = "aviso"
FAIL = "falha"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    hint: str = ""


def ollama_host() -> str:
    host = (
        os.environ.get("BETTY_OLLAMA_HOST")
        or os.environ.get("OLLAMA_HOST")
        or "http://127.0.0.1:11434"
    )
    if "://" not in host:
        host = f"http://{host}"
    return host.rstrip("/")


def _get_json(url: str, timeout: float = 3.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def ollama_models(timeout: float = 3.0) -> list[str] | None:
    try:
        data = _get_json(f"{ollama_host()}/api/tags", timeout)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return [str(item.get("name", "")) for item in data.get("models", []) if isinstance(item, dict)]


def check_ollama() -> Check:
    models = ollama_models()
    if models is None:
        return Check("Ollama", FAIL, f"sem resposta em {ollama_host()}", "Rode `ollama serve`.")
    return Check("Ollama", OK, f"{len(models)} modelo(s) em {ollama_host()}")


def check_models(required=("qwen2.5:3b", "moondream:latest")) -> list[Check]:
    models = ollama_models()
    if models is None:
        return [Check(f"Modelo {name}", WARN, "Ollama indisponível") for name in required]
    checks = []
    for name in required:
        base = name.split(":")[0]
        present = name in models or any(m.split(":")[0] == base for m in models)
        checks.append(
            Check(f"Modelo {name}", OK if present else FAIL,
                  "instalado" if present else "não instalado",
                  "" if present else f"`ollama pull {name}`")
        )
    return checks


def check_module(label: str, module: str, hint: str = "", *, required: bool = False) -> Check:
    found = importlib.util.find_spec(module) is not None
    if found:
        return Check(label, OK, f"módulo {module} disponível")
    return Check(label, FAIL if required else WARN, f"módulo {module} ausente", hint)


def check_binary(label: str, binary: str, hint: str = "", *, required: bool = False) -> Check:
    path = shutil.which(binary)
    if path:
        return Check(label, OK, path)
    return Check(label, FAIL if required else WARN, f"{binary} não encontrado", hint)


def check_input_access() -> Check:
    from .skills.input_activity import discover_devices

    devices = discover_devices()
    if not devices:
        return Check("Teclado/mouse (evdev)", WARN, "nenhum dispositivo em /dev/input")
    readable = [path for path in devices if os.access(path, os.R_OK)]
    if readable:
        return Check("Teclado/mouse (evdev)", OK, f"{len(readable)}/{len(devices)} legíveis")
    return Check(
        "Teclado/mouse (evdev)", WARN, "sem permissão de leitura",
        "sudo usermod -aG input $USER e entre de novo na sessão",
    )


def check_languagetool() -> Check:
    from .skills.typing.languagetool import languagetool_url

    url = languagetool_url().rsplit("/check", 1)[0] + "/languages"
    try:
        _get_json(url, 2.0)
    except (OSError, ValueError, urllib.error.URLError):
        return Check("LanguageTool local", WARN, f"sem resposta em {url}",
                     "Necessário só para o corretor de digitação.")
    return Check("LanguageTool local", OK, url)


def check_dictionary() -> Check:
    from .skills.typing.password import _DICTIONARY_PATHS

    for path in _DICTIONARY_PATHS:
        if path.exists():
            return Check("Dicionário pt-BR", OK, str(path))
    return Check("Dicionário pt-BR", WARN, "não encontrado (detector de senha mais rígido)",
                 "Instale hunspell-pt-br.")


def check_discord() -> Check:
    from .config import load_dotenv

    load_dotenv()
    if not os.environ.get("BETTY_DISCORD_TOKEN"):
        return Check("Discord", WARN, "BETTY_DISCORD_TOKEN não definido")
    if not os.environ.get("BETTY_DISCORD_OWNER_ID"):
        return Check("Discord", WARN, "sem BETTY_DISCORD_OWNER_ID: comandos no PC desativados")
    return Check("Discord", OK, "token e dono configurados")


def check_supabase() -> Check:
    try:
        from .config import supabase_config

        supabase_config()
    except ValueError as error:
        return Check("Supabase", WARN, str(error))
    return Check("Supabase", OK, "configurado")


def check_data_dir() -> Check:
    from .platform import betty_data_dir

    try:
        path = betty_data_dir()
        probe = path / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        return Check("Diretório de dados", FAIL, str(error))
    return Check("Diretório de dados", OK, str(path))


def run_all() -> list[Check]:
    checks = [
        check_data_dir(),
        check_ollama(),
        *check_models(),
        check_module("Áudio (sounddevice)", "sounddevice", "Instale PortAudio e o extra desktop."),
        check_module("Reconhecimento de voz (vosk)", "vosk"),
        check_module("Câmera (opencv)", "cv2"),
        check_module("Navegador (selenium)", "selenium", required=True),
        check_binary("Firefox", "firefox", "Necessário para o navegador da Betty."),
        check_binary("geckodriver", "geckodriver", "O Selenium Manager pode baixar sozinho."),
        check_binary("playerctl", "playerctl", "Controle de mídia no Linux."),
        check_input_access(),
        check_languagetool(),
        check_dictionary(),
        check_discord(),
        check_supabase(),
    ]
    try:
        from .diagnostics.snapshot import check_config, check_services, check_tasks

        checks += [check_config(), check_services(), check_tasks()]
    except Exception as error:  # o doctor nunca pode quebrar
        checks.append(Check("Autodiagnóstico", WARN, f"indisponível: {error}"))
    return checks


# -- métricas simples do sistema (sem psutil) ---------------------------------

def _read_cpu_times() -> tuple[int, int] | None:
    try:
        fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
    except (OSError, IndexError):
        return None
    values = [int(value) for value in fields]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return idle, sum(values)


def cpu_percent(interval: float = 0.3) -> float | None:
    first = _read_cpu_times()
    if first is None:
        try:
            import psutil

            return float(psutil.cpu_percent(interval=interval))
        except Exception:
            return None
    time.sleep(interval)
    second = _read_cpu_times()
    if second is None:
        return None
    idle = second[0] - first[0]
    total = second[1] - first[1]
    return 0.0 if total <= 0 else round(100.0 * (1 - idle / total), 1)


def memory_percent() -> float | None:
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            info[key] = int(value.split()[0])
        return round(100.0 * (1 - info["MemAvailable"] / info["MemTotal"]), 1)
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        try:
            import psutil

            return float(psutil.virtual_memory().percent)
        except Exception:
            return None


def status_summary() -> str:
    cpu = cpu_percent()
    ram = memory_percent()
    ollama = "online" if ollama_models(timeout=2) is not None else "offline"
    parts = [
        f"CPU {cpu:.0f}%" if cpu is not None else "CPU ?",
        f"RAM {ram:.0f}%" if ram is not None else "RAM ?",
        f"Ollama {ollama}",
    ]
    try:
        from .skills.mouse_activity import activity_backend, mouse_active_within

        backend = activity_backend()
        if backend:
            parts.append("usuário ativo" if mouse_active_within(300) else "usuário ausente")
    except Exception:
        pass
    return " · ".join(parts)
