"""Mensagens entre a Betty e o processo do renderizador (JSON, uma por linha).

Betty → renderizador:
    {"cmd": "config", ...AvatarConfig}     configuração completa
    {"cmd": "state", "expression", "talking", "mood", "mouth_level", "extras"}
    {"cmd": "show"} / {"cmd": "hide"}
    {"cmd": "react", "kind": "surprised", "seconds": 1.5}
    {"cmd": "quit"}

Renderizador → Betty:
    {"ev": "ready", "backend": "tk-x11", "screen": [w, h]}
    {"ev": "status", "visible": bool, "expression": "...", "animating": bool}
    {"ev": "moved", "x": int, "y": int}         usuário arrastou
    {"ev": "set", "changes": {...}}             escolha no menu (escala, opacidade...)
    {"ev": "hide"} / {"ev": "disable"}          pedidos do menu
    {"ev": "error", "message": "..."}

Um renderizador Live2D futuro fala o mesmo protocolo.
"""

from __future__ import annotations

import json

MAX_LINE = 64 * 1024


def encode(message: dict) -> str:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"


def decode(line: str) -> dict | None:
    """Mensagem válida (dict com "cmd" ou "ev") ou None; nunca lança."""
    if not line or len(line) > MAX_LINE:
        return None
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict) or not ({"cmd", "ev"} & data.keys()):
        return None
    return data
