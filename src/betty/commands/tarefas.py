"""Comandos de tarefas planejadas e de aprendizado.

Exemplos:
- "pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório"
- "planeja: abrir o spotify e me lembrar de beber água às 15h"
- "minhas tarefas", "progresso da tarefa 3", "pausa/retoma/cancela a tarefa 3"
- "o que você aprendeu", "sugestões de automação", "esquece o aprendizado sobre abrir steam"
- "lembra que para resolver X, faça Y", "como resolvo X"

Um plano sempre é mostrado e só começa depois de "confirmar tarefa".
"""

from __future__ import annotations

import re
import time

PLAN_CONFIRMATION_SECONDS = 180

_PLAN_REQUEST = re.compile(
    r"^(?:betty[, ]+)?(?:planej\w*|cri\w* (?:uma )?tarefa(?: para)?|tarefa)\s*[:,]?\s+(.+)$", re.I
)
_TASK_CONTROL = re.compile(r"\b(pausa|pause|retoma|retome|continua|cancela|cancele)\w*\s+(?:a\s+)?tarefa\s+(\d+)")
_TASK_STATUS = re.compile(r"\b(?:progresso|status|estado|como (?:esta|ta))\s+(?:da\s+)?tarefa\s+(\d+)|^tarefa (\d+)$")


def _say(b, texto):
    b.responder(texto, personalizar=False)


def _engine():
    from ..tarefas import get_engine

    return get_engine()


def _describe_plan(title, steps):
    partes = []
    for number, step in enumerate(steps, 1):
        alvo = next(iter(step["parametros"].values()), "") if step["parametros"] else ""
        deps = (f" (depois de {', '.join(str(d + 1) for d in step['depende_de'])})"
                if step["depende_de"] else "")
        partes.append(f"{number}. {step['tipo']}{': ' + str(alvo)[:60] if alvo else ''}{deps}")
    return f"Plano '{title}': " + "; ".join(partes)


def _propose(b, title, steps, priority):
    b.pending_task_plan = (title, steps, priority, time.monotonic() + PLAN_CONFIRMATION_SECONDS)
    _say(b, _describe_plan(title, steps) + ". Responda confirmar tarefa para começar, ou cancelar.")


def _pending_plan(b, normalized) -> bool:
    if b.pending_task_plan is None:
        return False
    title, steps, priority, expires = b.pending_task_plan
    b.pending_task_plan = None
    if normalized in {"confirmar tarefa", "confirmar", "pode comecar", "sim", "pode"}:
        if time.monotonic() > expires:
            _say(b, "A confirmação expirou; a tarefa não foi criada.")
            return True
        task = _engine().create(title, steps, priority=priority)
        _say(b, f"Tarefa {task.id} criada com {len(steps)} etapas. Começo quando o computador "
                "estiver livre e aviso quando terminar, com o resultado verificado.")
        return True
    if normalized in {"cancelar", "cancela", "nao", "deixa"}:
        _say(b, "Plano descartado.")
        return True
    return False


def _create(b, comando, normalized) -> bool:
    from ..tarefas import heuristic_plan, plan_with_model

    priority = 9 if re.search(r"\burgent\w*\b", normalized) else 5
    texto = re.sub(r"\burgente(?:mente)?\b", "", comando, flags=re.I).strip(" ,")
    plano = heuristic_plan(texto)
    if plano is None:
        match = _PLAN_REQUEST.match(texto)
        if not match:
            return False
        try:
            plano = plan_with_model(match.group(1))
        except ValueError as error:
            _say(b, f"Não consegui montar um plano: {error}.")
            return True
        except RuntimeError as error:
            _say(b, f"Preciso do modelo local para planejar isso e ele não respondeu: {error}")
            return True
    _propose(b, plano[0], plano[1], priority)
    return True


def _control(b, normalized) -> bool:
    if re.search(r"^(?:minhas |quais )?tarefas(?: ativas| pendentes)?\??$", normalized):
        tarefas = _engine().list()
        if not tarefas:
            _say(b, "Não há tarefas em andamento.")
        else:
            _say(b, "Tarefas: " + "; ".join(
                f"{t.id}. {t.title} ({t.status}, {t.progress()})" for t in tarefas[:8]))
        return True
    match = _TASK_STATUS.search(normalized)
    if match:
        task = _engine().get(int(match.group(1) or match.group(2)))
        _say(b, _engine().describe(task) + (f" Erro: {task.error}" if task and task.error else "")
             if task else "Não encontrei essa tarefa.")
        return True
    match = _TASK_CONTROL.search(normalized)
    if match:
        verbo, numero = match.group(1), int(match.group(2))
        engine = _engine()
        if verbo.startswith("paus"):
            ok, feito = engine.pause(numero), "pausada"
        elif verbo.startswith("cancel"):
            ok, feito = engine.cancel(numero), "cancelada"
        else:
            ok, feito = engine.resume(numero), "retomada"
        _say(b, f"Tarefa {numero} {feito}." if ok else f"Não consegui: a tarefa {numero} não está nesse estado.")
        return True
    return False


# --- aprendizado -------------------------------------------------------------

def _learner():
    from ..aprendizado import get_learner

    return get_learner()


def _learning(b, comando, normalized) -> bool:
    if re.search(r"\bo que (?:voce )?aprendeu\b|\b(?:relatorio de aprendizado|padroes de uso)\b", normalized):
        _say(b, _learner().report())
        return True
    if re.search(r"\bsugest\w+ de automac\w+\b", normalized):
        sugestoes = _learner().automation_suggestions()
        _say(b, " ".join(sugestoes) if sugestoes else "Ainda não vi repetições suficientes para sugerir automações.")
        return True
    if normalized in {"apaga todo o aprendizado", "zera o aprendizado", "apaga o aprendizado"}:
        b.pending_learning_reset = time.monotonic() + 60
        _say(b, "Isso apaga tudo o que aprendi sobre o seu uso (não mexe na memória). "
                "Responda confirmar apagar aprendizado.")
        return True
    if b.pending_learning_reset is not None:
        expires, b.pending_learning_reset = b.pending_learning_reset, None
        if normalized == "confirmar apagar aprendizado" and time.monotonic() <= expires:
            _learner().reset()
            _say(b, "Aprendizado apagado.")
            return True
    match = re.match(r"^esquec\w* o aprendizado (?:sobre |de )?(.+)$", normalized)
    if match:
        removidos = _learner().forget(match.group(1))
        _say(b, "Esqueci esse aprendizado." if removidos else "Não encontrei esse aprendizado.")
        return True
    match = re.match(r"^(?:lembra|lembre|anota)\w* que para (?:resolver|consertar|arrumar) (.+?),\s*(.+)$",
                     comando.strip(), re.IGNORECASE)
    if match:
        _learner().remember_solution(match.group(1), match.group(2))
        try:
            from ..memory_store import get_store

            get_store().remember("procedural", f"Para resolver {match.group(1)}: {match.group(2)}",
                                 source="user")
        except Exception:
            pass
        _say(b, "Anotado. Da próxima vez que isso acontecer eu lembro da solução.")
        return True
    match = re.match(r"^como (?:eu )?(?:resolvo|conserto|arrumo) (.+)$", normalized)
    if match:
        solucoes = _learner().find_solutions(match.group(1))
        if solucoes:
            _say(b, "Da última vez funcionou: " + " | ".join(s["solution"] for s in solucoes))
            return True
    return False


def handle_text(b, comando, normalized) -> bool:
    return (
        _pending_plan(b, normalized)
        or _control(b, normalized)
        or _learning(b, comando, normalized)
        or _create(b, comando, normalized)
    )
