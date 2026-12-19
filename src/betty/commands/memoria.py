"""Memória v3 por frase: relações e consultas por pessoa/projeto.

- "lembra que Ana trabalha no projeto Betty" → relação Ana —trabalha em→ Betty
- "lembra que Pedro é meu irmão" → pessoa Pedro com a relação "irmão"
- "o que você sabe sobre Ana" / "quem é Ana" → memórias e relações dela
- "como eu faço X" → memórias procedurais
"""

from __future__ import annotations

import re

_RELATION = re.compile(
    r"^(?:betty[, ]+)?(?:lembra|lembre|anota|anote)\w* que\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+)\s+"
    r"(trabalha|estuda|mora|participa|cuida|ajuda)\s+(?:em|no|na|nos|nas|do|da|com)\s+(.+?)[.!]?$",
    re.IGNORECASE,
)
_KINSHIP = re.compile(
    r"^(?:betty[, ]+)?(?:lembra|lembre|anota|anote)\w* que\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+)\s+[ée]\s+"
    r"(?:o |a )?(?:meu|minha)\s+([\wÀ-ÿ ]{3,30}?)[.!]?$",
    re.IGNORECASE,
)
_ABOUT = re.compile(r"^(?:o que (?:voce )?(?:sabe|lembra) (?:sobre|de|do|da)|quem e)\s+(.+?)\??$")
_HOW = re.compile(r"^como (?:eu )?(?:faco|faz|resolvo) (?:para |pra )?(.+?)\??$")


def _store():
    from ..memory_store import get_store

    return get_store()


def handle_text(b, comando, normalized) -> bool:
    texto = comando.strip()
    match = _RELATION.match(texto)
    if match:
        pessoa, verbo, alvo = match.group(1), match.group(2).lower(), match.group(3).strip()
        tipo_alvo = "projeto" if re.match(r"(?i)projeto\b", alvo) else "lugar" if verbo == "mora" else "coisa"
        alvo = re.sub(r"(?i)^projeto\s+", "", alvo)
        store = _store()
        record, _ = store.remember("semantic", f"{pessoa} {verbo} em {alvo}", source="user")
        store.relate(pessoa, f"{verbo} em", alvo, source_type="pessoa", target_type=tipo_alvo,
                     memory_id=record.id)
        store.link(record.id, pessoa, "pessoa")
        store.link(record.id, alvo, tipo_alvo)
        b.responder(f"Anotado: {pessoa} {verbo} em {alvo}.", personalizar=False)
        return True
    match = _KINSHIP.match(texto)
    if match:
        pessoa, relacao = match.group(1), match.group(2).strip().lower()
        store = _store()
        record, _ = store.remember("semantic", f"{pessoa} é {relacao} do usuário",
                                   key=f"pessoa:{pessoa.casefold()}", source="user")
        store.relate("usuário", relacao, pessoa, source_type="pessoa", target_type="pessoa",
                     memory_id=record.id)
        store.link(record.id, pessoa, "pessoa")
        b.responder(f"Anotado: {pessoa} ({relacao}).", personalizar=False)
        return True
    match = _ABOUT.match(normalized)
    if match:
        alvo = match.group(1).strip()
        store = _store()
        info = store.related(alvo)
        partes = [
            f"{r['destino']} é {r['relacao']} do usuário" if r["origem"] == "usuário"
            else f"{r['origem']} {r['relacao']} {r['destino']}"
            for r in info["relacoes"]
        ]
        vistos = set()
        for record in info["memorias"] + store.recall(alvo, limit=4):
            if record.id not in vistos:
                vistos.add(record.id)
                partes.append(record.content)
        if not partes:
            return False  # deixa o roteador/conversa tentar
        b.responder("O que eu sei: " + "; ".join(dict.fromkeys(partes))[:900] + ".",
                    personalizar=False)
        return True
    match = _HOW.match(normalized)
    if match:
        procedimentos = _store().recall(match.group(1), limit=3, kinds=("procedural",))
        if procedimentos:
            b.responder("Anotei antes: " + " | ".join(r.content for r in procedimentos),
                        personalizar=False)
            return True
    return False
