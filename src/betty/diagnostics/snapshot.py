"""Autodiagnóstico: integridade, configuração, serviços e comparação com o último estado saudável.

- ``check_module_integrity``: importa cada módulo da Betty e separa "dependência
  opcional ausente" (aviso) de "erro no código" (falha);
- ``check_config``: valida variáveis ``BETTY_*`` (números, perfis, URLs, layout);
- ``check_services``: serviços supervisionados mortos, reiniciando ou desativados;
- ``check_tasks``: tarefas marcadas como em execução sem executor (órfãs);
- ``record_healthy_startup``/``record_healthy_shutdown``: guardam um retrato do
  estado quando tudo estava bem; ``compare_with_last_healthy`` mostra o que mudou;
- ``write_report``: relatório JSON reproduzível (versões, plataforma, checagens,
  nomes das variáveis configuradas — **nunca** os valores de tokens e senhas).
"""

from __future__ import annotations

import importlib
import json
import os
import pkgutil
import platform
import sys
import time
from pathlib import Path

from ..health import FAIL, OK, WARN, Check

SNAPSHOT_FILE = "ultima_inicializacao_saudavel.json"
SECRET_HINTS = ("TOKEN", "KEY", "SECRET", "PASSWORD", "SENHA", "_ID", "SUPABASE", "EMAIL")
OPTIONAL_DEPENDENCIES = {
    "numpy", "scipy", "sounddevice", "soundfile", "vosk", "cv2", "kokoro", "nemo", "torch",
    "ollama", "watchdog", "mss", "pyautogui", "dbus_next", "ddgs", "openmeteo_requests",
    "requests_cache", "retry_requests", "pandas", "psutil", "libspotifyctl", "discord",
}
SKIP_MODULES = {"betty.__main__"}


def _data_dir() -> Path:
    from ..platform import betty_data_dir

    return betty_data_dir()


def check_module_integrity(package: str = "betty") -> list[Check]:
    base = importlib.import_module(package)
    broken, missing = [], []
    for info in pkgutil.walk_packages(base.__path__, prefix=f"{package}."):
        name = info.name
        if name in SKIP_MODULES or name.endswith(".main"):
            continue
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as error:
            root = (error.name or "").split(".")[0]
            (missing if root in OPTIONAL_DEPENDENCIES else broken).append(f"{name} ({error.name})")
        except OSError as error:  # ex.: PortAudio ausente
            missing.append(f"{name} ({error})")
        except Exception as error:
            broken.append(f"{name} ({type(error).__name__}: {error})")
    checks = []
    if broken:
        checks.append(Check("Integridade dos módulos", FAIL, "; ".join(broken)[:500],
                            "Erro no código ou dependência obrigatória faltando."))
    else:
        checks.append(Check("Integridade dos módulos", OK, "todos os módulos importam"))
    if missing:
        checks.append(Check("Dependências opcionais", WARN,
                            f"{len(missing)} módulo(s) sem extra: " + "; ".join(missing)[:400],
                            "uv sync --extra desktop instala os extras do desktop."))
    return checks


def check_config(environ=None) -> Check:
    """Valida as variáveis pelo catálogo central (betty.configuracao)."""
    from ..configuracao import validate

    problems = validate(environ)
    if problems:
        return Check("Configuração", WARN, "; ".join(problems)[:500], "Confira o .env (veja exemplo_.env).")
    return Check("Configuração", OK, "variáveis BETTY_* válidas")


def check_services() -> Check:
    from ..skills.registry import service_states

    states = service_states()
    if not states:
        return Check("Serviços de fundo", OK, "nenhum serviço iniciado (Betty não está rodando aqui)")
    bad = {name: info for name, info in states.items() if info["state"] in ("morto", "desativado")}
    restarting = [name for name, info in states.items() if info["state"] == "reiniciando"]
    if bad:
        detail = "; ".join(f"{n}: {i['state']} ({i.get('last_error') or 'sem erro'})" for n, i in bad.items())
        return Check("Serviços de fundo", FAIL, detail[:500], "Veja betty.log; reiniciar a Betty os recria.")
    if restarting:
        return Check("Serviços de fundo", WARN, "reiniciando: " + ", ".join(restarting))
    return Check("Serviços de fundo", OK, f"{len(states)} serviço(s) rodando")


def check_tasks() -> Check:
    from ..skills.registry import service_states

    try:
        from ..tarefas import get_engine

        engine = get_engine()
    except Exception as error:
        return Check("Tarefas", WARN, f"motor indisponível: {error}")
    executor = service_states().get("tasks", {}).get("state")
    orphans = engine.orphaned()
    if orphans and executor != "rodando":
        return Check("Tarefas", WARN, f"tarefa(s) {orphans} marcadas em execução sem executor",
                     "Elas voltam para a fila na próxima inicialização (ou rode betty doctor --reparar).")
    ativas = len(engine.list())
    return Check("Tarefas", OK, f"{ativas} tarefa(s) ativa(s)")


def repair() -> list[str]:
    """Correções seguras e reversíveis (nada é apagado)."""
    feitos = []
    try:
        from ..tarefas import get_engine

        recuperadas = get_engine().recover_interrupted()
        if recuperadas:
            feitos.append(f"{recuperadas} tarefa(s) órfã(s) devolvida(s) à fila")
    except Exception as error:
        feitos.append(f"tarefas: não consegui reparar ({error})")
    try:
        from ..features import get_manager

        manager = get_manager()
        expiradas = manager.clear_expired_pauses() if hasattr(manager, "clear_expired_pauses") else 0
        if expiradas:
            feitos.append(f"{expiradas} pausa(s) expirada(s) removida(s)")
    except Exception:
        pass
    data_dir = _data_dir()
    if not os.access(data_dir, os.W_OK):
        feitos.append(f"sem permissão de escrita em {data_dir}: corrija com chmod u+w")
    return feitos or ["nada precisou de reparo"]


def _summary(checks: list[Check]) -> dict:
    return {check.name: check.status for check in checks}


def record_healthy_startup(checks: list[Check] | None = None) -> bool:
    """Guarda o retrato se não houver falhas (para comparar depois)."""
    from ..health import run_all

    checks = checks if checks is not None else run_all()
    if any(check.status == FAIL for check in checks):
        return False
    snapshot = {
        "quando": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "python": sys.version.split()[0],
        "plataforma": platform.platform(),
        "checagens": _summary(checks),
        "variaveis": sorted(k for k in os.environ if k.startswith("BETTY_")),
    }
    (_data_dir() / SNAPSHOT_FILE).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    return True


def record_healthy_shutdown() -> None:
    """No encerramento normal, registra quando a Betty parou bem."""
    path = _data_dir() / SNAPSHOT_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    data["ultimo_encerramento_normal"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def compare_with_last_healthy(checks: list[Check]) -> list[str]:
    try:
        previous = json.loads((_data_dir() / SNAPSHOT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["ainda não há registro de uma inicialização saudável"]
    diffs = []
    if previous.get("python") != sys.version.split()[0]:
        diffs.append(f"Python mudou: {previous.get('python')} → {sys.version.split()[0]}")
    before = previous.get("checagens", {})
    for name, status in _summary(checks).items():
        if before.get(name) not in (None, status):
            diffs.append(f"{name}: {before[name]} → {status}")
    variaveis = set(k for k in os.environ if k.startswith("BETTY_"))
    antes = set(previous.get("variaveis", []))
    if variaveis - antes:
        diffs.append("variáveis novas: " + ", ".join(sorted(variaveis - antes)))
    if antes - variaveis:
        diffs.append("variáveis removidas: " + ", ".join(sorted(antes - variaveis)))
    return diffs or [f"igual à última inicialização saudável ({previous.get('quando')})"]


def write_report(checks: list[Check], destination: Path | None = None) -> Path:
    destination = destination or (_data_dir() / "diagnostics")
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / time.strftime("doctor-%Y%m%d-%H%M%S.json")
    report = {
        "quando": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version,
        "plataforma": platform.platform(),
        "ambiente_grafico": os.environ.get("XDG_CURRENT_DESKTOP", ""),
        "variaveis_configuradas": {
            k: ("<definida>" if any(h in k for h in SECRET_HINTS) else os.environ[k])
            for k in sorted(os.environ) if k.startswith("BETTY_")
        },
        "checagens": [check.__dict__ for check in checks],
        "comparacao": compare_with_last_healthy(checks),
    }
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
