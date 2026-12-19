"""Autonomia (estudos em segundo plano) e interesses do usuário."""

from __future__ import annotations

import re
import time

from . import normalize

SIDE_EFFECT_ACTIONS = {
    "AUTONOMY_DO_ONE",
    "AUTONOMY_PAUSE",
    "AUTONOMY_RESUME",
    "AUTONOMY_STOP",
    "AUTONOMY_LUCAS_SEARCH",
    "AUTONOMY_GITHUB_SEARCH",
}

_STOP = r"(?:desativ\w*|deslig\w*|pare|parar|stop|disable)"
_PAUSE = r"(?:pause|pausar|pare|parar|interromp\w*)"
_RESUME = r"(?:retome|retoma|retomar|continue|continua|continuar|resume|resumir)"
_SUBJECTS = r"(?:autonomia|estudos?|atividades? autonomas?)"


def has_side_effect(acao: str) -> bool:
    return acao in SIDE_EFFECT_ACTIONS or acao.startswith("AUTONOMY_LEARN|")


def _verb_near_subject(verbs, normalized):
    return bool(
        re.search(rf"\b{verbs}\b.{{0,40}}\b{_SUBJECTS}\b", normalized)
        or re.search(rf"\b{_SUBJECTS}\b.{{0,40}}\b{verbs}\b", normalized)
    )


def action_matches_request(acao: str, comando: str) -> bool:
    """O texto pediu claramente a ação de autonomia que o modelo escolheu?

    Evita que uma classificação errada do modelo pause, pare ou dispare
    estudos sem o usuário ter pedido.
    """
    normalized = normalize(comando)
    if acao == "AUTONOMY_STOP":
        return _verb_near_subject(_STOP, normalized) or bool(
            re.search(r"\bpare suas atividades\b", normalized)
        )
    if acao == "AUTONOMY_PAUSE":
        return _verb_near_subject(_PAUSE, normalized) or bool(
            re.search(r"\bpare suas atividades\b", normalized)
        )
    if acao == "AUTONOMY_RESUME":
        return _verb_near_subject(_RESUME, normalized)
    if acao == "AUTONOMY_DO_ONE":
        return bool(
            re.search(r"\bfa[cç]a algo interessante\b|\bescolh\w* algo\b", normalized)
            or re.search(r"\b(?:estude|estuda|aprenda|aprende)\b", normalized)
        )
    if acao == "AUTONOMY_LUCAS_SEARCH":
        return bool(
            re.search(r"\b(?:pesquise|pesquisar|procure|procurar|busque|buscar)\b", normalized)
            and re.search(r"\b(?:interesse|interesses|assunto|tema)\b", normalized)
        )
    if acao == "AUTONOMY_GITHUB_SEARCH":
        return bool(
            re.search(r"\bgithub\b", normalized)
            and re.search(r"\b(?:projeto|projetos|procure|buscar|busque|pesquise)\b", normalized)
        )
    if acao.startswith("AUTONOMY_LEARN|"):
        return bool(
            re.search(r"\b(?:aprenda|aprender|estude|estudar|pesquise|pesquisar)\b", normalized)
        )
    return False


def _say(b, texto):
    b.responder(texto, personalizar=False)


def _status(b, acao, comando, contexto):
    status = b._get_autonomy_manager().status()
    if status["active"]:
        active = status["active"]
        _say(b, f"Estou estudando {active['topic']} ({active['category']}). "
                f"Autonomia {'ativada' if status['enabled'] else 'desativada'}.")
    elif status["enabled"] and status["paused"]:
        _say(b, "Meus estudos estão pausados.")
    elif status["enabled"]:
        _say(b, "A autonomia está ativada; aguardarei o próximo intervalo configurado.")
    else:
        _say(b, "Não há atividade autônoma em andamento.")


def _studying(b, acao, comando, contexto):
    status = b._get_autonomy_manager().status()
    active = status["active"]
    if active:
        _say(b, f"Estou estudando {active['topic']}, por {active['category']}.")
        return
    latest = b.activity_history(1)
    estado = "ativada" if status["enabled"] and not status["paused"] else "pausada ou desativada"
    _say(
        b,
        f"No momento estou sem uma atividade ativa. Autonomia {estado}."
        + (f" Minha última atividade foi {latest[-1]['topic']}." if latest else ""),
    )


def _learned_today(b, acao, comando, contexto):
    records = b.knowledge_learned_today()
    if not records:
        _say(b, "Ainda não registrei aprendizados hoje.")
        return
    _say(b, "Hoje registrei: " + "; ".join(
        f"{item['subject']} ({item.get('evidence_status', 'unverified')})" for item in records[:8]
    ))


def _discoveries(b, acao, comando, contexto):
    records = b.recent_discoveries(5)
    if not records:
        _say(b, "Ainda não registrei descobertas.")
        return
    _say(b, "Descobertas recentes: " + "; ".join(
        f"{item['subject']}: {item.get('explanation') or 'fontes reunidas; revisão pendente'}"
        for item in records
    ))


def _projects(b, acao, comando, contexto):
    _say(b, b.describe_projects())


def _lucas_search(b, acao, comando, contexto):
    b._get_autonomy_manager().request_activity(owner="lucas")
    _say(b, "Vou pesquisar um assunto do seu perfil em segundo plano.")


def _github_search(b, acao, comando, contexto):
    b._get_autonomy_manager().request_activity(owner="lucas", mode="projects")
    _say(b, "Vou procurar projetos relacionados aos seus interesses. "
            "A atividade verificará páginas acessíveis, sem executar código externo.")


def _lucas_history(b, acao, comando, contexto):
    records = b.lucas_research_history(8)
    if not records:
        _say(b, "Ainda não há pesquisas autônomas registradas sobre seus interesses.")
        return
    _say(b, "Pesquisas sobre seus interesses: " + "; ".join(
        f"{item['topic']} ({item.get('state', 'sem estado')})" for item in records
    ))


def _learn(b, acao, comando, contexto):
    topic = acao.partition("|")[2].strip()
    owner = "lucas"
    try:
        b.add_interest(topic, owner="lucas", state="learning", source="explicit_learning_request")
    except ValueError:
        owner = None
    b._get_autonomy_manager().request_activity(owner=owner, topic=topic, mode="concept")
    _say(b, f"Vou estudar {topic} em segundo plano e guardar as fontes.")


def _interest_list(b, acao, comando, contexto):
    interests = b.get_interests("lucas")
    _say(b, "Seus interesses ativos: " + (
        ", ".join(item["name"] for item in interests[:30]) if interests else "nenhum cadastrado"
    ))


def _interest_add(b, acao, comando, contexto):
    topic = acao.partition("|")[2].strip()
    try:
        interest = b.add_interest(topic, source="user_explicit")
    except ValueError as error:
        _say(b, f"Não cadastrei esse interesse: {error}")
    else:
        _say(b, f"Adicionei {interest['name']} aos seus interesses.")


def _interest_remove(b, acao, comando, contexto):
    topic = acao.partition("|")[2].strip()
    _say(b, "Removi o assunto das novidades; o histórico foi preservado."
            if b.remove_interest(topic) else "Não encontrei esse interesse.")


def _interest_correct(b, acao, comando, contexto):
    _, old_name, new_name = acao.split("|", 2)
    try:
        changed = b.rename_interest(old_name, new_name)
    except ValueError as error:
        _say(b, f"Não corrigi o interesse: {error}")
    else:
        _say(b, "Interesse corrigido." if changed else "Não encontrei esse interesse.")


def _interest_progress(b, acao, comando, contexto):
    _, topic, progress = acao.split("|", 2)
    _say(b, "Atualizei o progresso do assunto."
            if b.update_interest_progress(topic, progress)
            else "Não encontrei esse interesse para atualizar.")


def _do_one(b, acao, comando, contexto):
    b._get_autonomy_manager().request_activity()
    _say(b, "Escolhi uma atividade para fazer em segundo plano. "
            "Pode perguntar o que estou estudando.")


def _pause(b, acao, comando, contexto):
    b._get_autonomy_manager().pause()
    _say(b, "Parei as atividades autônomas; posso continuar quando você pedir.")


def _resume(b, acao, comando, contexto):
    b._get_autonomy_manager().resume()
    _say(b, "Retomei os estudos autônomos. "
            "A primeira atividade respeitará o intervalo inicial configurado.")


def _stop(b, acao, comando, contexto):
    b._get_autonomy_manager().stop()
    _say(b, "Autonomia desativada. Nenhuma nova atividade será iniciada.")


ACTIONS = {
    "AUTONOMY_STATUS": _status,
    "AUTONOMY_STUDYING": _studying,
    "AUTONOMY_LEARNED_TODAY": _learned_today,
    "AUTONOMY_DISCOVERIES": _discoveries,
    "AUTONOMY_PROJECTS": _projects,
    "AUTONOMY_LUCAS_SEARCH": _lucas_search,
    "AUTONOMY_GITHUB_SEARCH": _github_search,
    "AUTONOMY_LUCAS_HISTORY": _lucas_history,
    "INTEREST_LIST": _interest_list,
    "AUTONOMY_DO_ONE": _do_one,
    "AUTONOMY_PAUSE": _pause,
    "AUTONOMY_RESUME": _resume,
    "AUTONOMY_STOP": _stop,
}

PREFIXES = [
    ("AUTONOMY_LEARN|", _learn),
    ("INTEREST_ADD|", _interest_add),
    ("INTEREST_REMOVE|", _interest_remove),
    ("INTEREST_CORRECT|", _interest_correct),
    ("INTEREST_PROGRESS|", _interest_progress),
]


# --- relatórios por frase ------------------------------------------------------

def handle_text(b, comando, normalized) -> bool:
    import re

    from .. import relatorio_autonomia as rel

    def say(texto):
        b.responder(texto, personalizar=False)

    if re.search(r"\b(?:relatorio da autonomia|o que voce fez sozinha|o que voce fez hoje)\b", normalized):
        desde = time.time() - 86400 if "hoje" in normalized else None
        say(rel.describe(rel.activity_report(desde=desde)))
        repetidos = rel.repeated_topics()
        if repetidos:
            say("Temas repetidos: " + ", ".join(f"{t} ({n}x)" for t, n in repetidos[:4]) + ".")
        return True
    if re.search(r"\b(?:o que aconteceu enquanto eu (?:estava|tava) fora|resumo desde a ultima (?:vez|sessao))\b",
                 normalized):
        say(rel.since_last_session() or "Não tenho registro da última sessão.")
        return True
    match = re.match(r"^(?:historico da autonomia|atividades da autonomia)(?: pagina (\d+))?$", normalized)
    if match:
        pagina = int(match.group(1) or 1)
        itens, total = rel.browse(pagina)
        if not itens:
            say("A autonomia ainda não tem histórico.")
        else:
            linhas = [f"{(i.get('completed_at') or '')[:16].replace('T', ' ')} {i.get('topic', '?')} "
                      f"({i.get('state', '?')})" for i in itens]
            say(f"Página {min(pagina, total)} de {total}: " + "; ".join(linhas))
        return True
    match = re.match(r"^(?:temas|assuntos) relacionados (?:a|com|ao|a) (.+)$", normalized)
    if match:
        temas = rel.related_to(match.group(1))
        say("Relacionados: " + ", ".join(temas) if temas else "Não encontrei nada relacionado.")
        return True
    return False
