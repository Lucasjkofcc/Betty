"""Ligar/desligar funcionalidades por voz ou texto durante a sessão.

Cobre o monitor de digitação, o gerenciador de funcionalidades (pausar,
retomar, perfil, status) e as chaves da sessão (detecção facial, comentários
da tela, reclamações). Recebe o comando já normalizado.
"""

from __future__ import annotations

import re

from .. import features
from . import normalize

_TYPING_WORDS = r"\b(?:olhar|olhando|olha|digitacao|digitando|digito|corretor|teclado)\b"
_TYPING_TARGET = re.compile(_TYPING_WORDS)
_TYPING_PAUSE = re.compile(r"\b(?:para|pare|parar|desativ\w*|desliga\w*|nao)\b.{0,25}" + _TYPING_WORDS)
_TYPING_RESUME = re.compile(
    r"\b(?:pode|volta\w*|ativ\w*|reativ\w*|liga\w*|retoma\w*)\b.{0,25}" + _TYPING_WORDS
)

_FEATURE_PAUSE = re.compile(r"\b(?:pausa|pausar|pause|suspend\w*)\b")
_FEATURE_RESUME = re.compile(r"\b(?:retoma|retomar|retome|despausa\w*|continua\w*)\b")
_FEATURE_MINUTES = re.compile(r"\bpor\s+(\d+)\s*(min|minutos?|h|horas?)\b")
_FEATURE_STATUS = re.compile(
    r"\b(?:status|estado)\s+(?:das?\s+)?(?:skills?|funcionalidades|funcoes|recursos)\b"
)
_FEATURE_WHY = re.compile(r"\bpor\s*que\b.*\b(?:pausad\w*|desativad\w*|parad\w*|desligad\w*)\b")
_FEATURE_PROFILE = re.compile(
    r"\b(?:perfil|modo)\s+(economic\w*|equilibrad\w*|complet\w*|padrao|auto\w*)\b"
)

_DISABLE = re.compile(
    r"\b(?:desativ(?:a|ar|e)|desliga|pare|para|off|desabilit(?:a|ar|e)|"
    r"não (?:faça|faca|reclame)|nao (?:faca|reclame)|stop|disable)\b"
)
_ENABLE = re.compile(
    r"\b(?:reativ(?:a|ar|e)|ativ(?:a|ar|e)|liga|habilit(?:a|ar|e)|on|start|enable)\b"
)
_FACIAL = re.compile(
    r"(?:face\s*check|facial(?:\s*check)?|deteccao\s+facial|"
    r"reconhecimento\s+facial|biometria\s+facial|camera\s+facial)"
)
_SCREEN_COMMENTS = re.compile(
    r"(?:reclama(?:cao|coes)?|comentarios?|complaints?|screen\s+comments?)."
    r"{0,30}(?:tela|janela|screen)|"
    r"(?:tela|janela|screen).{0,30}"
    r"(?:reclama(?:cao|coes)?|comentarios?|complaints?|screen\s+comments?)"
)
_PERIODIC_COMPLAINTS = re.compile(
    r"(?:reclama(?:cao|coes)?|reclam(?:ar|ando)|comentarios?).{0,30}"
    r"(?:tempo\s+em\s+tempo|periodic(?:a|o)|de\s+vez\s+em\s+quando|"
    r"eventualmente|de\s+tempo\s+em\s+tempo|intervalos?|periodicamente)"
)
_COMPLAINTS = re.compile(r"\b(?:reclama(?:cao|coes)?|reclamacoes|reclamacao|complaints?|nagging)\b")

_PAUSE_MEDIA_VERBS = {"pausa", "pausar", "pause", "parar", "pare"}
_PAUSE_MEDIA_OBJECTS = {"musica", "som", "midia", "spotify", "player"}


def is_pause_media_command(comando) -> bool:
    words = set(re.findall(r"\w+", normalize(comando)))
    return bool(words & _PAUSE_MEDIA_VERBS) and bool(words & _PAUSE_MEDIA_OBJECTS)


def _say(b, texto):
    b.responder(b.finalizar_resposta(texto), personalizar=False)


def handle_typing_monitor(b, normalized) -> bool:
    if not _TYPING_TARGET.search(normalized) or re.search(r"\b(?:tela|janela|screen)\b", normalized):
        return False
    pausing = bool(_TYPING_PAUSE.search(normalized))
    resuming = bool(_TYPING_RESUME.search(normalized)) and not pausing
    if not pausing and not resuming:
        return False
    from ..skills.typing.monitor import get_monitor

    monitor = get_monitor()
    if monitor is None:
        _say(b, "O monitor de digitação não está ligado. Defina BETTY_TYPING_MONITOR=1.")
        return True
    if pausing:
        monitor.pause()
        _say(b, "Parei de olhar o que você digita. O que estava em memória foi apagado.")
    else:
        monitor.resume()
        _say(b, "Voltei a olhar o que você digita.")
    return True


def handle_feature_manager(b, normalized) -> bool:
    """Pausar/retomar/consultar funcionalidades e trocar o perfil de recursos."""
    manager = features.get_manager()
    if _FEATURE_STATUS.search(normalized):
        linhas = []
        for nome in features.FEATURES:
            st = manager.status(nome)
            if st["state"] != "ativa":
                linhas.append(f"{st['label']}: {st['state']} ({st['reason']})")
        texto = f"Perfil {manager.effective_profile()}. " + (
            "; ".join(linhas) if linhas else "Todas as funcionalidades estão ativas."
        )
        b.responder(texto, personalizar=False)
        return True

    perfil = _FEATURE_PROFILE.search(normalized)
    if perfil and re.search(r"\b(?:usa|use|ativa|muda|troca|coloca|liga)\w*\b", normalized):
        nome = {"econ": "economica", "equi": "equilibrada", "comp": "completa",
                "padr": "padrao", "auto": "auto"}[perfil.group(1)[:4]]
        manager.set_profile(nome)
        b.responder(f"Perfil de recursos alterado para {nome}.", personalizar=False)
        return True

    pausing = bool(_FEATURE_PAUSE.search(normalized))
    resuming = bool(_FEATURE_RESUME.search(normalized))
    asking = bool(_FEATURE_WHY.search(normalized))
    if not (pausing or resuming or asking):
        return False
    feature = features.resolve(normalized)
    if feature is None:
        return False
    label = feature.label.capitalize()
    if asking:
        st = manager.status(feature.name)
        b.responder(f"{label}: {st['state']}, {st['reason'] or 'não está pausada'}.", personalizar=False)
    elif pausing:
        minutos = None
        match = _FEATURE_MINUTES.search(normalized)
        if match:
            minutos = float(match.group(1)) * (60 if match.group(2).startswith("h") else 1)
        manager.pause(feature.name, minutes=minutos, reason="pausada por comando")
        quando = f" por {minutos:g} minutos" if minutos else " até você pedir para retomar"
        b.responder(f"{label} pausada{quando}.", personalizar=False)
    else:
        manager.resume(feature.name)
        b.responder(f"{label} retomada.", personalizar=False)
    return True


def handle_session_feature(b, comando) -> bool:
    normalized = normalize(comando)
    if handle_typing_monitor(b, normalized) or handle_feature_manager(b, normalized):
        return True
    disable_marker = _DISABLE.search(normalized)
    enable_marker = _ENABLE.search(normalized)
    if not disable_marker and not enable_marker:
        return False
    enabling = bool(enable_marker) and not bool(disable_marker)

    if _FACIAL.search(normalized):
        b.set_facial_check_enabled(enabling)
        _say(b, "Detecção facial ativada." if enabling else "Detecção facial desativada.")
        return True
    if _SCREEN_COMMENTS.search(normalized):
        b.session_screen_complaints_enabled = enabling
        _say(b, "Comentários periódicos da tela ativados." if enabling
             else "Comentários periódicos da tela desativados nesta sessão.")
        return True
    if _PERIODIC_COMPLAINTS.search(normalized):
        b.session_attention_enabled = enabling
        _say(b, "Reclamações periódicas ativadas." if enabling
             else "Reclamações periódicas desativadas nesta sessão.")
        return True
    if _COMPLAINTS.search(normalized):
        b.set_complaints_enabled(enabling)
        _say(b, "Reclamações ativadas." if enabling else "Reclamações desativadas nesta sessão.")
        return True
    return False
