"""Lembretes e agenda."""

from __future__ import annotations

import time


def _create(b, acao, comando, contexto):
    partes = acao.split("|", 3)
    if len(partes) != 4:
        b.responder("Diga a data, o horário e o que devo lembrar.")
        return
    _, data_hora, recorrencia, descricao = partes
    try:
        lembrete = b.create_reminder(data_hora, recorrencia, descricao)
    except (OSError, RuntimeError, ValueError) as error:
        b.responder(f"Não consegui criar esse lembrete: {error}")
        return
    data = time.strftime("%d/%m/%Y", time.strptime(lembrete["due_at"], "%Y-%m-%dT%H:%M"))
    horario = lembrete["due_at"][11:16]
    b.responder(f"Lembrete anotado: {lembrete['title']}, em {data} às {horario}.")


def _details(b, acao, comando, contexto):
    b.responder("Diga também a data, o horário e o que devo lembrar.")


def _today(b, acao, comando, contexto):
    try:
        lembretes = b.list_today_reminders()
    except (OSError, RuntimeError, ValueError) as error:
        b.responder(f"Não consegui consultar a agenda: {error}")
        return
    if not lembretes:
        b.responder("Sua agenda de hoje está vazia. Aproveite enquanto pode.")
        return
    itens = [
        f"{lembrete['due_at'][11:16]} — {lembrete['title']} (lembrete {lembrete['id']})"
        for lembrete in lembretes
    ]
    b.responder("Para hoje: " + "; ".join(itens) + ".")


def _pending(b, acao, comando, contexto):
    try:
        lembretes = b.list_pending_reminders()
    except (OSError, RuntimeError, ValueError) as error:
        b.responder(f"Não consegui consultar os lembretes: {error}")
        return
    if not lembretes:
        b.responder("Você não tem lembretes pendentes. Que milagre.")
        return
    itens = [
        f"número {lembrete['id']}: {lembrete['title']}, "
        f"{lembrete['due_at'][:16].replace('T', ' às ')}"
        for lembrete in lembretes
    ]
    b.responder("Pendentes: " + "; ".join(itens) + ".")


def _complete(b, acao, comando, contexto):
    try:
        identificador = int(acao.split("|", 1)[1].strip())
        concluido = b.complete_reminder(identificador)
    except (IndexError, OSError, RuntimeError, ValueError) as error:
        b.responder(f"Não consegui concluir esse lembrete: {error}")
        return
    if concluido:
        b.responder(f"O lembrete {identificador} foi concluído.")
    else:
        b.responder(f"Não encontrei um lembrete pendente com o número {identificador}.")


ACTIONS = {
    "REMINDER_DETAILS": _details,
    "TODAY_AGENDA": _today,
    "PENDING_REMINDERS": _pending,
}

PREFIXES = [
    ("CREATE_REMINDER|", _create),
    ("COMPLETE_REMINDER|", _complete),
]
