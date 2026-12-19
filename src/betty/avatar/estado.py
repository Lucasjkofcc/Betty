"""Estado visual: qual expressão mostrar e se a boca está animando.

A expressão vem do estado REAL da Betty (humor de ``betty.humor``, fala do
TTS, processamento de comando, tarefa pesada), nunca da análise do texto.
A fala não substitui a expressão: irritada falando = rosto irritado com a
boca animando.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

EXPRESSIONS = (
    "idle", "talking", "happy", "sad", "irritated", "angry", "furious",
    "dramatic", "surprised", "thinking", "sleepy", "busy",
)

# Nomes em português aceitos nos comandos ("muda a expressão para feliz").
EXPRESSION_ALIASES = {
    "neutra": "idle", "normal": "idle", "idle": "idle",
    "falando": "talking", "talking": "talking",
    "feliz": "happy", "animada": "happy", "happy": "happy",
    "triste": "sad", "sentida": "sad", "sad": "sad",
    "irritada": "irritated", "irritated": "irritated",
    "zangada": "angry", "brava": "angry", "angry": "angry",
    "furiosa": "furious", "furious": "furious",
    "dramatica": "dramatic", "dramatic": "dramatic",
    "surpresa": "surprised", "surprised": "surprised",
    "pensando": "thinking", "pensativa": "thinking", "thinking": "thinking",
    "sonolenta": "sleepy", "com sono": "sleepy", "sleepy": "sleepy",
    "ocupada": "busy", "busy": "busy",
}

# Estados de ``betty.humor.STATES`` → expressão. O humor hoje tem cinco
# estados; zangada/furiosa existem como expressões (comando manual ou um
# humor futuro), sem inventar estados no sistema de personalidade.
MOOD_TO_EXPRESSION = {
    "normal": "idle",
    "irritada": "irritated",
    "sentida": "sad",
    "zangada": "angry",
    "furiosa": "furious",
    "dramatica": "dramatic",
    "animada": "happy",
    "ocupada": "busy",
}


@dataclass
class Signals:
    """Leitura do estado da Betty num instante."""

    mood: str = "normal"
    speaking: bool = False
    thinking: bool = False        # processando um comando do usuário
    busy: bool = False            # tarefa pesada / etapa de tarefa rodando
    sleepy: bool = False          # usuário inativo há muito tempo ou madrugada
    reaction: str | None = None   # reação curta (surprised, happy...) ainda válida
    manual: str | None = None     # expressão escolhida por comando, ainda válida


@dataclass
class VisualState:
    """O que o renderizador deve mostrar (campos extras servem ao Live2D)."""

    expression: str = "idle"
    talking: bool = False
    mood: str = "normal"
    mouth_level: float = 0.0      # reservado: abertura da boca 0..1 (lip sync)
    extras: dict = field(default_factory=dict)

    def to_message(self) -> dict:
        return {"cmd": "state", **asdict(self)}


def mood_expression(mood: str) -> str:
    return MOOD_TO_EXPRESSION.get(mood, "idle")


def resolve_expression(signals: Signals) -> str:
    """Prioridade: escolha manual > reação > pensando > ocupada > humor > sono > neutra.

    Falando, o humor prevalece sobre "pensando"/"ocupada" (a Betty já está
    respondendo) e a boca anima sobre o rosto emocional.
    """
    if signals.manual in EXPRESSIONS:
        return signals.manual
    if signals.reaction in EXPRESSIONS:
        return signals.reaction
    mood = mood_expression(signals.mood)
    if signals.speaking:
        return mood
    if signals.thinking:
        return "thinking"
    if signals.busy:
        return "busy"
    if mood != "idle":
        return mood
    if signals.sleepy:
        return "sleepy"
    return "idle"


def visual_state(signals: Signals) -> VisualState:
    return VisualState(expression=resolve_expression(signals), talking=signals.speaking,
                       mood=signals.mood)


def parse_expression(texto: str) -> str | None:
    texto = texto.strip().casefold()
    return EXPRESSION_ALIASES.get(texto) or (texto if texto in EXPRESSIONS else None)
