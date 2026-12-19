"""Fala, modo silencioso, conversa contínua e humor.

- "cala a boca", "para de falar", "chega": interrompe a fala e esvazia a fila.
  Por voz isso só funciona entre falas (o microfone fica pausado enquanto a
  Betty fala, para ela não ouvir a si mesma); por texto ou Discord, a qualquer momento.
- "modo silencioso" / "sai do modo silencioso": responde por notificação, sem
  falar e sem pausar sua música.
- "conversa contínua ligada/desligada": escuta continuação sem "Betty".
- "qual seu humor", "como você está".
- "estou saindo" / "voltei": modo ausente (avisos pelo Discord).
- "abre o painel": Central de Controle local; "quais plugins".
"""

from __future__ import annotations

import re


def _say(b, texto):
    b.responder(texto, personalizar=False)


def handle_text(b, comando, normalized) -> bool:
    if re.fullmatch(r"(?:betty )?(?:cala a boca|para de falar|pare de falar|chega|silencio|shh+)", normalized):
        descartadas = b.stop_speaking()
        print(f"[Betty] Fala interrompida ({descartadas} na fila descartada(s)).")
        return True
    if re.search(r"\b(?:sai|saia|desliga\w*|desativa\w*)\b.*\bmodo silencioso\b", normalized):
        b.silent_mode = False
        _say(b, "Modo silencioso desligado. Voltei a falar.")
        return True
    if re.search(r"\bmodo silencioso\b|\bfica quieta\b|\bfala menos\b", normalized):
        b.silent_mode = True
        b.stop_speaking()
        _say(b, "Modo silencioso: respondo por notificação e no terminal, sem pausar seu áudio.")
        return True
    if re.search(r"\bconversa continua\b", normalized):
        ligar = not re.search(r"\b(?:desliga\w*|desativa\w*|sem|para|pare)\b", normalized)
        if ligar and b.conversation_window <= 0:
            b.conversation_window = 6.0
        elif not ligar:
            b.conversation_window = 0.0
        _say(b, f"Conversa contínua {'ligada' if ligar else 'desligada'}.")
        return True
    if re.search(r"\b(?:abr\w*|mostr\w*) (?:o )?(?:painel|central de controle)\b", normalized):
        from ..painel import open_panel

        url = open_panel(browser=True)
        print(f"[Betty] Central de Controle: {url}")
        _say(b, "Abri a Central de Controle no navegador.")
        return True
    if re.search(r"\b(?:quais|lista\w*) (?:os )?plugins\b", normalized):
        from ..plugins import describe

        _say(b, "; ".join(describe()) or "Nenhum plugin carregado.")
        return True
    if re.fullmatch(r"(?:estou saindo|vou sair|to saindo|modo ausente|fui)", normalized):
        from ..contexto import set_away

        set_away(True)
        _say(b, "Modo ausente: mando os avisos pelo Discord até você voltar.")
        return True
    if re.fullmatch(r"(?:voltei|cheguei|to de volta|estou de volta|sai do modo ausente)", normalized):
        from ..contexto import set_away

        set_away(False)
        _say(b, "Bem-vindo de volta. Os avisos voltam a ser por aqui.")
        return True
    if re.search(r"\b(?:qual (?:e )?(?:o )?seu humor|como voce (?:esta|ta)|ta de bom humor)\b", normalized):
        from ..humor import get_mood

        estado = get_mood().state
        frases = {
            "normal": "Normal. Tolerando você como sempre.",
            "irritada": "Irritada. Você me ignorou, caso não tenha notado.",
            "sentida": "Sentida. Mas vou superar, porque sou superior.",
            "dramatica": "Dramática. Você repete as coisas e eu sofro.",
            "animada": "De bom humor, surpreendentemente.",
        }
        _say(b, frases[estado] + " (É só o humor da personagem, não sentimento de verdade.)")
        return True
    return False
