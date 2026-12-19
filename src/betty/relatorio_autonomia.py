"""Relatórios da autonomia: o que a Betty fez sozinha, sem ler o código dela.

- ``activity_report(desde)``: atividades, estados, temas e erros desde um momento;
- ``repeated_topics``: temas pesquisados várias vezes (sinal de que ela está em
  círculos; a autonomia usa isso para evitar repetir);
- ``related_to(tema)``: conhecimentos ligados a um tema;
- ``browse(pagina)``: histórico paginado para voz/painel;
- ``since_last_session``: resumo do que aconteceu desde que a Betty foi fechada
  (marca guardada em ``ultima_sessao.json``).
"""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime

from .platform import betty_data_dir


def _ts(value) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _history(limit=500):
    from .skills.autonomy import activity_history

    return activity_history(limit)


def activity_report(desde: float | None = None, records=None) -> dict:
    records = _history() if records is None else records
    if desde is not None:
        records = [r for r in records if _ts(r.get("completed_at") or r.get("started_at")) >= desde]
    states = Counter(r.get("state", "?") for r in records)
    topics = Counter(str(r.get("topic", "")).strip() for r in records if r.get("topic"))
    errors = [e for r in records for e in r.get("errors", []) if e]
    return {
        "atividades": len(records),
        "estados": dict(states),
        "temas": topics.most_common(8),
        "conhecimentos": sum(len(r.get("knowledge_ids") or []) for r in records),
        "erros": errors[-5:],
    }


def repeated_topics(records=None, minimum: int = 3) -> list[tuple[str, int]]:
    from .commands import normalize

    records = _history() if records is None else records
    counts = Counter(normalize(str(r.get("topic", ""))) for r in records if r.get("topic"))
    return [(topic, n) for topic, n in counts.most_common() if n >= minimum]


def related_to(tema: str) -> list[str]:
    from .skills.autonomy import _related_topics

    return [t for t in _related_topics(tema) if t.casefold() != tema.casefold()]


def browse(pagina: int = 1, por_pagina: int = 5, records=None) -> tuple[list[dict], int]:
    records = list(reversed(_history() if records is None else records))
    total_paginas = max(1, -(-len(records) // por_pagina))
    pagina = min(max(1, pagina), total_paginas)
    inicio = (pagina - 1) * por_pagina
    return records[inicio:inicio + por_pagina], total_paginas


def describe(report: dict) -> str:
    if not report["atividades"]:
        return "A autonomia não fez nada nesse período."
    nomes = {"completed": "concluída(s)", "failed": "com falha", "cancelled": "cancelada(s)",
             "skipped": "pulada(s)", "concluida": "concluída(s)", "falhou": "com falha"}
    estados = ", ".join(f"{n} {nomes.get(estado, estado)}" for estado, n in report["estados"].items())
    temas = ", ".join(t for t, _ in report["temas"][:5])
    texto = (f"{report['atividades']} atividade(s) ({estados}); "
             f"{report['conhecimentos']} conhecimento(s) novo(s). Temas: {temas}.")
    if report["erros"]:
        texto += f" {len(report['erros'])} erro(s) recente(s)."
    return texto


# --- desde a última sessão ---------------------------------------------------

def _marker():
    return betty_data_dir() / "ultima_sessao.json"


def mark_session_end(now: float | None = None) -> None:
    try:
        _marker().write_text(json.dumps({"encerrada_em": now or time.time()}), encoding="utf-8")
    except OSError:
        pass


def last_session_end() -> float | None:
    try:
        return float(json.loads(_marker().read_text(encoding="utf-8"))["encerrada_em"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def since_last_session() -> str:
    """Resumo para o início da sessão: tempo fora, autonomia e tarefas retomadas."""
    fim = last_session_end()
    if fim is None:
        return ""
    partes = []
    horas = (time.time() - fim) / 3600
    partes.append(f"Você ficou {horas:.0f} h fora." if horas >= 1 else "")
    try:
        report = activity_report(desde=fim)
        if report["atividades"]:
            partes.append("Autonomia: " + describe(report))
    except Exception:
        pass
    try:
        from .tarefas import get_engine

        pendentes = get_engine().list(active_only=True)
        if pendentes:
            partes.append(f"{len(pendentes)} tarefa(s) continuam de onde pararam: "
                          + ", ".join(f"{t.title} ({t.progress()})" for t in pendentes[:4]) + ".")
    except Exception:
        pass
    return " ".join(p for p in partes if p)
