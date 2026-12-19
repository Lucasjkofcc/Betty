"""Pesquisa na web, memória chave→valor e conversa livre."""

from __future__ import annotations

_QUESTION_STARTS = (
    "qual ", "quem ", "onde ", "quando ", "como ", "por que ", "porque ",
    "o que ", "você lembra", "voce lembra",
)


def _search_web(b, acao, comando, contexto):
    partes = acao.split("|", 1)
    query = partes[1].strip() if len(partes) > 1 else comando
    print(f"[Betty] Pesquisando: {query}")
    b.log_event("search_started", query_length=len(query))
    try:
        resultados = b.search_web(query) or []
    except Exception as error:
        print(f"[Betty] A busca web falhou: {error}")
        b.log_event("search_failed", level=40, error=str(error))
        resultados = []
    if not resultados:
        b.log_event("search_empty")
        b.responder("Não consegui pesquisar na web agora.")
        return
    try:
        resumo = b.summarize_search(query, resultados)
    except RuntimeError as error:
        print(f"[Betty] Falha ao resumir a pesquisa: {error}")
        b.log_event("search_summary_failed", level=40, error=str(error))
        b.responder(
            b.finalizar_resposta("Não consegui resumir os resultados com o modelo local."),
            personalizar=False,
        )
        return
    print(f"[Betty] {resumo}")
    b.log_event("search_completed", result_count=len(resultados), response_length=len(resumo))
    b._append_history("Betty", resumo)
    b._emit(resumo)


def _save_memory(b, acao, comando, contexto):
    comando_lower = comando.lower().strip()
    if comando_lower.endswith("?") or comando_lower.startswith(_QUESTION_STARTS):
        mensagem = b.personalizar_resposta("Isso parece ser uma pergunta. Memória não alterada.")
        print(f"[Betty] {mensagem}")
        return
    partes = acao.split("|", 2)
    if len(partes) == 3:
        b.save_memory(partes[1].strip(), partes[2].strip())
        b.responder("A Betty vai se lembrar disso.")


def _get_memory(b, acao, comando, contexto):
    partes = acao.split("|", 1)
    if len(partes) != 2:
        return
    valor = b.get_memory(partes[1].strip())
    if valor is None:
        b.responder("Não tenho essa informação na memória. Eu diria")
    else:
        b.responder(f"Na minha memória, é: {valor}. Eu diria")


def _unknown(b, acao, comando, contexto):
    try:
        resposta = b.conversar(comando, contexto)
    except RuntimeError as error:
        print(f"[Betty] Falha na conversa local: {error}")
        b.responder(
            b.finalizar_resposta(
                "Não consegui responder agora porque o modelo local não está disponível."
            ),
            personalizar=False,
        )
        return
    print(f"[Betty] {resposta}")
    b._append_history("Betty", resposta)
    b._emit(resposta)
    from ..humor import remember_conversation

    remember_conversation(comando)


ACTIONS = {"UNKNOWN": _unknown}

PREFIXES = [
    ("SEARCH_WEB", _search_web),
    ("SAVE_MEMORY|", _save_memory),
    ("GET_MEMORY|", _get_memory),
]
