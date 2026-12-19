"""Tratamento dos comandos da Betty, separado do laço principal.

Cada módulo cuida de uma área e expõe:

- ``ACTIONS``: ação exata do roteador → handler;
- ``PREFIXES``: lista ``(prefixo, handler)`` para ações com parâmetros
  (``"CREATE_REMINDER|..."``, ``"VOLUME_UP 10"``...).

Um handler recebe ``(b, acao, comando, contexto)``. ``b`` é o módulo
``betty.main``: estado da sessão (confirmações pendentes, histórico, flags) e
as funções das skills são lidos dele **na hora da chamada**. Isso mantém um
único lugar para o estado e permite que os testes troquem ``main.responder``,
``main.classify`` etc. sem saber em qual módulo o comando foi tratado.
"""

from __future__ import annotations

import re
import sys
import unicodedata


def app():
    """O módulo ``betty.main`` já carregado (estado e funções da sessão)."""
    module = sys.modules.get("betty.main")
    if module is None:
        from .. import main as module
    return module


def normalize(comando: str) -> str:
    """Minúsculas, sem acentos, espaços simples e sem pontuação nas pontas."""
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", normalized).strip(" \t.,!?;:")


def _modules():
    from . import agenda, autonomia, conversa, midia, navegador, sistema, whatsapp
    from ..plugins import plugin_action_modules

    return (sistema, agenda, midia, whatsapp, conversa, autonomia, navegador,
            *plugin_action_modules())


_exact = None
_prefixes = None


def _tables():
    global _exact, _prefixes
    if _exact is None:
        exact, prefixes = {}, []
        for module in _modules():
            for name, handler in getattr(module, "ACTIONS", {}).items():
                if name in exact:
                    raise RuntimeError(f"ação duplicada: {name}")
                exact[name] = handler
            prefixes.extend(getattr(module, "PREFIXES", ()))
        _exact, _prefixes = exact, prefixes
    return _exact, _prefixes


def handler_for(acao: str):
    exact, prefixes = _tables()
    handler = exact.get(acao)
    if handler is not None:
        return handler
    for prefix, candidate in prefixes:
        if acao.startswith(prefix):
            return candidate
    return None


def text_handlers():
    """Comandos reconhecidos por frase, antes do roteador de IA (ordem importa)."""
    from . import (area_transferencia, autonomia, avatar, conta, memoria, navegador, pacotes,
                   sistema_operacional, tarefas, voz)
    from ..plugins import plugin_text_handlers

    # pacotes primeiro: responde à sua própria confirmação ("confirmar instalação").
    # avatar antes de voz: "modo silencioso do avatar" não é o modo silencioso da Betty.
    return (pacotes.handle_text, avatar.handle_text, area_transferencia.handle_text, voz.handle_text, conta.handle_text, tarefas.handle_text,
            sistema_operacional.handle_text, navegador.handle_text, autonomia.handle_text,
            memoria.handle_text, *plugin_text_handlers())


def handle_text(b, comando: str, normalized: str) -> bool:
    for handler in text_handlers():
        if handler(b, comando, normalized):
            return True
    return False


def known_actions() -> list[str]:
    """Ações e prefixos tratados (usado pela documentação automática)."""
    exact, prefixes = _tables()
    return sorted(exact) + sorted(prefix for prefix, _ in prefixes)


def dispatch(b, acao: str, comando: str, contexto: str) -> bool:
    """Executa o handler da ação; False se nenhuma área a reconhece."""
    handler = handler_for(acao)
    if handler is None:
        return False
    from ..aprendizado import active_learner

    learner = active_learner()
    if learner is not None:
        try:
            learner.record_action(acao)
        except Exception:
            pass
    handler(b, acao, comando, contexto)
    return True
