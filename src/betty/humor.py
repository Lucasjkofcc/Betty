"""Humor da Betty: estado de personagem persistente que muda tom e voz.

É uma convenção de personagem, não um sentimento: a Betty pode "ficar
irritada" quando é ignorada, mas nunca afirma ter emoções humanas reais (o
prompt diz isso explicitamente).

- Estados: normal, irritada, sentida, dramatica, animada.
- Gatilhos simples (agradecimento → animada; ofensa → sentida; ser ignorada
  pela atenção → irritada; pedido repetido → dramatica).
- Decai para ``normal`` depois de ``DECAY_SECONDS``.
- Persiste em ``humor.json`` (sobrevive a reinícios).
- ``prompt_hint`` entra no prompt do Qwen; ``voice_speed`` muda a velocidade do TTS.
- ``remember_conversation`` guarda na memória episódica só palavras-chave do
  assunto e o humor — nunca a conversa inteira.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

STATES = ("normal", "irritada", "sentida", "dramatica", "animada")
DECAY_SECONDS = 30 * 60

_HINTS = {
    "normal": "",
    "irritada": "Você está (como personagem) irritada: respostas mais secas e impacientes, "
                "mas ainda ajuda direito.",
    "sentida": "Você está (como personagem) sentida: um pouco magoada e passivo-agressiva, "
               "sem deixar de ajudar.",
    "dramatica": "Você está (como personagem) dramática: exagere suspiros e queixas teatrais, "
                 "em uma frase no máximo.",
    "animada": "Você está (como personagem) de bom humor: ainda orgulhosa, mas mais calorosa.",
}
_SPEED = {"normal": 1.0, "irritada": 1.08, "sentida": 0.93, "dramatica": 0.95, "animada": 1.05}

_THANKS = re.compile(r"\b(?:obrigad[oa]|valeu|brigad[oa]|muito bem|boa betty|te amo|voce e demais)\b")
_INSULT = re.compile(r"\b(?:burra|idiota|inutil|lixo|imbecil|estupida|cala a boca)\b")


_listeners: list = []


def add_mood_listener(callback) -> None:
    """Chamado com o novo estado sempre que o humor muda (ex.: o avatar)."""
    if callback not in _listeners:
        _listeners.append(callback)


def _notify(estado: str) -> None:
    for callback in list(_listeners):
        try:
            callback(estado)
        except Exception:
            pass


def _path() -> Path:
    from .platform import betty_data_dir

    return betty_data_dir() / "humor.json"


class Mood:
    def __init__(self, path: Path | None = None, *, clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        self._state = {"estado": "normal", "desde": 0.0, "motivo": ""}
        self._loaded = False
        self._last_commands: list[str] = []

    def _file(self) -> Path:
        return self.path or _path()

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            data = json.loads(self._file().read_text(encoding="utf-8"))
            if data.get("estado") in STATES:
                self._state = data
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            self._file().write_text(json.dumps(self._state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    @property
    def state(self) -> str:
        with self._lock:
            self._load()
            decayed = (self._state["estado"] != "normal"
                       and self.clock() - self._state["desde"] > DECAY_SECONDS)
            if decayed:
                self._state = {"estado": "normal", "desde": self.clock(), "motivo": "passou"}
                self._save()
            estado = self._state["estado"]
        if decayed:
            _notify(estado)
        return estado

    def set(self, estado: str, motivo: str = "") -> None:
        if estado not in STATES:
            raise ValueError(f"humor inválido: {estado}")
        with self._lock:
            self._load()
            changed = self._state.get("estado") != estado
            self._state = {"estado": estado, "desde": self.clock(), "motivo": motivo[:80]}
            self._save()
        if changed:
            _notify(estado)

    def observe_user(self, normalized: str) -> str:
        """Ajusta o humor pela mensagem do usuário (já normalizada)."""
        if _INSULT.search(normalized):
            self.set("sentida", "ofendida pelo usuário")
        elif _THANKS.search(normalized):
            self.set("animada", "elogiada")
        else:
            self._last_commands = (self._last_commands + [normalized])[-4:]
            if len(self._last_commands) >= 3 and len(set(self._last_commands[-3:])) == 1:
                self.set("dramatica", "pedido repetido")
        return self.state

    def ignored(self) -> None:
        """A atenção percebeu que o usuário ignorou a Betty."""
        self.set("irritada", "ignorada")

    def prompt_hint(self) -> str:
        hint = _HINTS[self.state]
        if not hint:
            return ""
        return (hint + " Isso é só o tom da personagem: nunca diga que sente emoções "
                "humanas de verdade.")

    def voice_speed(self) -> float:
        return _SPEED[self.state]


_mood = Mood()


def get_mood() -> Mood:
    return _mood


# --- respostas adaptativas ---------------------------------------------------

_SIMPLE = re.compile(r"^(?:oi|ola|e ai|bom dia|boa tarde|boa noite|tudo bem|beleza|"
                     r"obrigad[oa]|valeu|sim|nao|ok)\b")
_DEEP = re.compile(r"\b(?:explica\w*|por que|porque|como funciona|diferenca|compar\w*|"
                   r"detalh\w*|passo a passo|ensina\w*|vantagens|desvantagens)\b")


def response_budget(normalized: str) -> tuple[int, str]:
    """Tamanho da resposta: (máximo de tokens, instrução de estilo)."""
    words = len(normalized.split())
    if _SIMPLE.match(normalized) or words <= 4:
        return 90, "Responda em uma ou duas frases curtas."
    if _DEEP.search(normalized) or words >= 25:
        return 420, "Explique com clareza, em até dois parágrafos ou uma lista curta."
    return 220, "Responda de forma direta, em poucas frases."


def persona_reminder(history_size: int) -> str:
    """Reforço de personalidade em conversas longas (o modelo tende a "esquecer")."""
    if history_size < 8:
        return ""
    return ("Lembrete: você continua sendo a Betty — orgulhosa, sarcástica e prestativa — "
            "mesmo depois de muitas mensagens. Não vire uma assistente genérica.")


def remember_conversation(texto: str) -> None:
    """Memória emocional fictícia: assunto (palavras-chave) + humor, por 30 dias."""
    try:
        from . import memory_store

        store = memory_store._store
        if store is None:
            return
        termos = sorted(memory_store._terms(texto), key=len, reverse=True)[:5]
        if len(termos) < 2:
            return
        store.remember(
            "episodic",
            f"Conversamos sobre {', '.join(termos)}; a Betty estava {get_mood().state}.",
            source="conversa",
            confidence=0.6,
            ttl=30 * 86400,
        )
    except Exception:
        pass
