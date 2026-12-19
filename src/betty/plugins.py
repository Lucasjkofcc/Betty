"""Plugins internos: funcionalidades novas sem mexer no núcleo.

Um plugin é um módulo em ``betty/extensoes/`` (ou um pacote instalado que
declare o entry point ``betty.plugins``) que expõe ``PLUGIN = Plugin(...)``:

- metadados: nome, versão, descrição;
- ``api_version``: versão desta API interna; incompatível = não carrega;
- ``requires``: módulos Python necessários; faltando = desativado, com motivo;
- ``permission``: ``safe`` (roda direto), ``confirm`` (cada comando pede
  confirmação; o text_handler precisa de um atributo ``matches(normalizado)``)
  ou ``owner_only`` (recusado em comandos remotos/Discord);
- ``text_handler(b, comando, normalizado) -> bool``: frases que ele reconhece;
- ``actions``/``prefixes``: ações do roteador (como em ``betty.commands``);
- ``step_kinds``: tipos de etapa para o motor de tarefas;
- ``start(stop_event)``/``stop()``: ciclo de vida padronizado.

Carregamento sob demanda: o módulo só é importado na primeira vez que um
comando passa pelos plugins. Isolamento: exceções de um plugin viram uma
resposta curta e um registro no log; depois de 3 falhas seguidas ele é
desativado até reiniciar. ``BETTY_PLUGINS_DISABLED=nome1,nome2`` desliga
plugins específicos.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import pkgutil
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

API_VERSION = 1
MAX_FAILURES = 3
CONFIRM_SECONDS = 60

SAFE, CONFIRM, OWNER_ONLY = "safe", "confirm", "owner_only"


@dataclass
class Plugin:
    name: str
    version: str
    description: str
    api_version: int = API_VERSION
    requires: tuple[str, ...] = ()
    permission: str = SAFE
    text_handler: Callable | None = None
    actions: dict = field(default_factory=dict)
    prefixes: list = field(default_factory=list)
    step_kinds: list = field(default_factory=list)
    start: Callable | None = None
    stop: Callable | None = None
    commands_help: tuple[str, ...] = ()


@dataclass
class LoadedPlugin:
    plugin: Plugin
    module: str
    enabled: bool = True
    reason: str = ""
    failures: int = 0


_loaded: dict[str, LoadedPlugin] | None = None
_lock = threading.RLock()


def _disabled_names() -> set[str]:
    raw = os.environ.get("BETTY_PLUGINS_DISABLED", "")
    return {item.strip().casefold() for item in raw.split(",") if item.strip()}


def _candidate_modules() -> list[str]:
    names = []
    try:
        from . import extensoes

        names += [f"{extensoes.__name__}.{info.name}"
                  for info in pkgutil.iter_modules(extensoes.__path__) if not info.name.startswith("_")]
    except ImportError:
        pass
    try:
        from importlib.metadata import entry_points

        names += [ep.value.split(":")[0] for ep in entry_points(group="betty.plugins")]
    except Exception:
        pass
    return names


def validate(plugin: Plugin) -> str:
    """Motivo para não ativar o plugin ('' = pode ativar)."""
    if plugin.api_version != API_VERSION:
        return f"feito para a API {plugin.api_version}; esta Betty usa a API {API_VERSION}"
    if plugin.permission not in (SAFE, CONFIRM, OWNER_ONLY):
        return f"permissão inválida: {plugin.permission}"
    if (plugin.permission == CONFIRM and plugin.text_handler is not None
            and not callable(getattr(plugin.text_handler, "matches", None))):
        # sem matches(), o pedido de confirmação engoliria qualquer frase
        return "plugin 'confirm' com text_handler precisa de text_handler.matches(normalizado)"
    missing = [name for name in plugin.requires if importlib.util.find_spec(name) is None]
    if missing:
        return "faltam dependências: " + ", ".join(missing)
    if plugin.name.casefold() in _disabled_names():
        return "desativado em BETTY_PLUGINS_DISABLED"
    return ""


def load_all(*, force: bool = False) -> dict[str, LoadedPlugin]:
    global _loaded
    with _lock:
        if _loaded is not None and not force:
            return _loaded
        loaded: dict[str, LoadedPlugin] = {}
        for module_name in _candidate_modules():
            try:
                module = importlib.import_module(module_name)
                plugin = getattr(module, "PLUGIN")
            except Exception as error:
                name = module_name.rsplit(".", 1)[-1]
                loaded[name] = LoadedPlugin(Plugin(name, "?", "não carregou"), module_name,
                                            False, f"erro ao importar: {type(error).__name__}: {error}")
                continue
            reason = validate(plugin)
            loaded[plugin.name] = LoadedPlugin(plugin, module_name, not reason, reason)
            if not reason:
                try:
                    from .tarefas import register_step_kind

                    for kind in plugin.step_kinds:
                        register_step_kind(kind)
                except Exception as error:
                    print(f"[Betty Plugins] {plugin.name}: tipos de etapa ignorados ({error})")
        _loaded = loaded
        return loaded


def active() -> list[LoadedPlugin]:
    return [item for item in load_all().values() if item.enabled]


def _record_failure(item: LoadedPlugin, error: Exception):
    from .app_logging import log_event

    item.failures += 1
    log_event("plugin_failed", level=40, plugin=item.plugin.name,
              error=type(error).__name__, detail=str(error)[:200])
    if item.failures >= MAX_FAILURES:
        item.enabled = False
        item.reason = f"desativado após {MAX_FAILURES} falhas seguidas (reinicie para tentar de novo)"


def _guard(item: LoadedPlugin, handler: Callable) -> Callable:
    """Permissões e isolamento de falhas para um handler do plugin."""
    def run(b, *args):
        if not item.enabled:
            return False
        remote = getattr(getattr(b, "_output", None), "sink", None) is not None
        if item.plugin.permission == OWNER_ONLY and remote:
            b.responder(f"O plugin {item.plugin.name} só aceita comandos feitos no próprio PC.",
                        personalizar=False)
            return True
        try:
            if item.plugin.permission == CONFIRM:
                return _ask_confirmation(b, item, handler, args)
            result = handler(b, *args)
        except Exception as error:
            _record_failure(item, error)
            b.responder(f"O plugin {item.plugin.name} falhou; o erro foi registrado.", personalizar=False)
            return True
        item.failures = 0
        return result

    return run


def _ask_confirmation(b, item, handler, args):
    # Descobre se o handler reconhece o comando sem executar: o plugin de
    # permissão "confirm" deve implementar ``matches(normalizado)``.
    matches = getattr(handler, "matches", None)
    normalized = args[-1] if args else ""
    if matches is not None and not matches(normalized):
        return False
    b.pending_plugin_action = (item, handler, args, time.monotonic() + CONFIRM_SECONDS)
    b.responder(f"O plugin {item.plugin.name} quer executar isso. Responda confirmar plugin.",
                personalizar=False)
    return True


def _pending_handler(b, comando, normalized):
    pending = getattr(b, "pending_plugin_action", None)
    if pending is None:
        return False
    item, handler, args, expires = pending
    b.pending_plugin_action = None
    if normalized == "confirmar plugin" and time.monotonic() <= expires:
        try:
            handler(b, *args)
        except Exception as error:
            _record_failure(item, error)
            b.responder(f"O plugin {item.plugin.name} falhou; o erro foi registrado.", personalizar=False)
        return True
    return normalized in {"cancelar", "cancela", "nao"}


def plugin_text_handlers() -> list[Callable]:
    handlers = [_pending_handler]
    for item in active():
        if item.plugin.text_handler is not None:
            handlers.append(_guard(item, item.plugin.text_handler))
    return handlers


class _ActionModule:
    def __init__(self, item: LoadedPlugin):
        self.ACTIONS = {name: _guard(item, handler) for name, handler in item.plugin.actions.items()}
        self.PREFIXES = [(prefix, _guard(item, handler)) for prefix, handler in item.plugin.prefixes]


def plugin_action_modules() -> list:
    return [_ActionModule(item) for item in active() if item.plugin.actions or item.plugin.prefixes]


def start_all(stop_event: threading.Event) -> None:
    from .skills.registry import safe_thread

    for item in active():
        if item.plugin.start is not None:
            safe_thread(item.plugin.start, name=f"plugin-{item.plugin.name}"[:15],
                        args=(stop_event,), stop_event=stop_event, max_restarts=3)


def stop_all() -> None:
    for item in active():
        if item.plugin.stop is not None:
            try:
                item.plugin.stop()
            except Exception as error:
                print(f"[Betty Plugins] {item.plugin.name} falhou ao encerrar: {error}")


def describe() -> list[str]:
    linhas = []
    for item in load_all().values():
        p = item.plugin
        estado = "ativo" if item.enabled else f"inativo ({item.reason})"
        linhas.append(f"{p.name} {p.version} [{p.permission}] — {p.description}: {estado}")
    return linhas
