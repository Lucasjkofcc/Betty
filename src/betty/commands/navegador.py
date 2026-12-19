"""Controle do Firefox da Betty."""

from __future__ import annotations

import time

BROWSER_CONFIRMATION_SECONDS = 60


def _arg(acao):
    return acao.partition("|")[2].strip()


def _bool_action(attribute, ok, fail, *, with_arg=False):
    """Handler para ações que só devolvem sucesso/fracasso."""
    def handler(b, acao, comando, contexto):
        function = getattr(b, attribute)
        result = function(_arg(acao)) if with_arg else function()
        b.responder(ok if result else fail)

    return handler


def _open(b, acao, comando, contexto):
    b.responder(b.open_personal_site(_arg(acao)))


def _search(b, acao, comando, contexto):
    from ..navegacao import record_search

    record_search(_arg(acao))
    results = b.search_browser(_arg(acao), max_results=5)
    if results:
        lines = [f"{item['number']}. {item['title']} — {item['url']}" for item in results[:5]]
        b.responder("Resultados: " + " ".join(lines))
    else:
        b.responder("Não consegui encontrar resultados no Mojeek pelo Firefox da Betty.")


def _needs_confirmation(b, kind, target) -> bool:
    """Cliques em comprar/excluir/enviar/pagar... pedem confirmação, ligada à página."""
    from ..skills.browser import classify_browser_action

    if classify_browser_action(target) != "confirmation_required":
        return False
    try:
        page_context = f"{b.get_current_url()} | {b.get_page_title()}"
    except Exception:
        page_context = ""
    b.pending_browser_click = (kind, target, time.monotonic() + BROWSER_CONFIRMATION_SECONDS,
                               page_context)
    b.responder(f"Clicar em '{target}' pode comprar, enviar ou apagar algo. "
                "Responda confirmar clique ou cancelar.", personalizar=False)
    return True


def _click_text(b, acao, comando, contexto):
    text = _arg(acao)
    if _needs_confirmation(b, "texto", text):
        return
    b.responder("Clique realizado." if b.click_text(text) else f"Não encontrei '{text}'.")


def _click_element(b, acao, comando, contexto):
    selector = _arg(acao)
    if _needs_confirmation(b, "seletor", selector):
        return
    b.responder("Clique realizado." if b.click_element(selector) else "Não encontrei esse elemento.")


def _result(b, acao, comando, contexto):
    number = _arg(acao)
    b.responder(
        f"Resultado {number} aberto."
        if b.click_result(number)
        else "Esse resultado não está disponível. Faça uma pesquisa novamente."
    )


def _type(attribute, ok):
    def handler(b, acao, comando, contexto):
        _, selector, text = acao.split("|", 2)
        b.responder(ok if getattr(b, attribute)(selector, text) else "Não encontrei o campo.")

    return handler


def _read(b, acao, comando, contexto):
    page = b.read_page()
    if page.get("error"):
        b.responder("Não consegui ler a página atual.")
    elif page.get("text"):
        b.responder(page["text"][:3000])
    else:
        b.responder("A página não possui texto visível útil.")


def _results(b, acao, comando, contexto):
    results = b.get_search_results()
    if not results:
        b.responder("Não há resultados numerados disponíveis.")
        return
    b.responder("Resultados: " + " ".join(
        f"{item['number']}. {item['title']} — {item['url']}" for item in results[:10]
    ))


def _links(b, acao, comando, contexto):
    links = b.get_links()
    if links:
        b.responder("Links: " + " ".join(f"{item['title']} — {item['url']}" for item in links[:10]))
    else:
        b.responder("Não encontrei links relevantes.")


def _structure(b, acao, comando, contexto):
    structure = b.get_page_structure()
    b.responder(
        f"Estrutura: título {structure.get('title') or 'indisponível'}; "
        f"{structure.get('links', 0)} links; "
        f"{structure.get('forms', 0)} formulários."
    )


def _read_element(b, acao, comando, contexto):
    text = b.read_element(_arg(acao))
    b.responder(text if text else "Não encontrei o elemento ou ele está vazio.")


def _switch_tab(b, acao, comando, contexto):
    number = _arg(acao)
    b.responder(f"Aba {number} ativada." if b.switch_tab(number) else "Essa aba não existe.")


def _scroll(b, acao, comando, contexto):
    parts = acao.split("|", 2)
    b.responder("Página rolada." if b.scroll_page(parts[1], int(parts[2]))
                else "Não consegui rolar a página.")


def _submit(b, acao, comando, contexto):
    """Enviar formulário sempre pede confirmação, ligada à página atual."""
    selector = _arg(acao)
    try:
        page_context = f"{b.get_current_url()} | {b.get_page_title()}"
    except Exception:
        page_context = ""
    b.pending_browser_action = (
        selector,
        time.monotonic() + b.BROWSER_CONFIRMATION_SECONDS,
        page_context,
    )
    b.responder(
        "Confirmar o envio pode publicar ou transmitir dados. "
        "Responda confirmar envio ou cancelar.",
        personalizar=False,
    )


def _select(b, acao, comando, contexto):
    _, selector, value = acao.split("|", 2)
    b.responder("Opção selecionada." if b.select_option(selector, value)
                else "Não consegui selecionar a opção.")


def _url(b, acao, comando, contexto):
    url = b.get_current_url()
    b.responder(url if url else "Nenhuma página está aberta no Firefox da Betty.")


def _title(b, acao, comando, contexto):
    title = b.get_page_title()
    b.responder(title if title else "Nenhuma página está aberta no Firefox da Betty.")


ACTIONS = {
    "BROWSER_READ": _read,
    "BROWSER_RESULTS": _results,
    "BROWSER_LINKS": _links,
    "BROWSER_STRUCTURE": _structure,
    "BROWSER_BACK": _bool_action("go_back", "Voltei para a página anterior.", "Não consegui voltar."),
    "BROWSER_FORWARD": _bool_action("go_forward", "Avancei.", "Não consegui avançar."),
    "BROWSER_REFRESH": _bool_action("refresh_page", "Página atualizada.", "Não consegui atualizar."),
    "BROWSER_NEW_TAB": _bool_action("new_tab", "Nova aba aberta.", "Não consegui abrir uma nova aba."),
    "BROWSER_CLOSE_TAB": _bool_action("close_tab", "Aba atual fechada.", "Não consegui fechar a aba."),
    "BROWSER_CLOSE": _bool_action(
        "close_browser", "Fechei o Firefox da Betty.", "Não consegui fechar o Firefox da Betty."
    ),
    "BROWSER_URL": _url,
    "BROWSER_TITLE": _title,
}

PREFIXES = [
    ("BROWSER_OPEN|", _open),
    ("BROWSER_SEARCH|", _search),
    ("BROWSER_CLICK_TEXT|", _click_text),
    ("BROWSER_CLICK|", _click_element),
    ("BROWSER_RESULT|", _result),
    ("BROWSER_TYPE|", _type("type_text", "Texto digitado.")),
    ("BROWSER_CLEAR_TYPE|", _type("clear_and_type", "Campo preenchido.")),
    ("BROWSER_READ_ELEMENT|", _read_element),
    ("BROWSER_SWITCH_TAB|", _switch_tab),
    ("BROWSER_SCROLL|", _scroll),
    ("BROWSER_PRESS|", _bool_action(
        "press_key", "Tecla pressionada.", "Não consegui pressionar a tecla.", with_arg=True)),
    ("BROWSER_SUBMIT|", _submit),
    ("BROWSER_SELECT|", _select),
    ("BROWSER_DOUBLE_CLICK|", _bool_action(
        "double_click_element", "Duplo clique realizado.", "Não encontrei o elemento.", with_arg=True)),
    ("BROWSER_HOVER|", _bool_action(
        "hover_element", "Cursor posicionado.", "Não encontrei o elemento.", with_arg=True)),
]


# --- frases (antes do roteador) ----------------------------------------------

def handle_text(b, comando, normalized) -> bool:
    import re

    from .. import navegacao

    def say(texto):
        b.responder(texto, personalizar=False)

    if re.fullmatch(r"(?:quais |lista\w* )?(?:as )?abas(?: abertas)?", normalized):
        say(navegacao.tabs_description())
        return True
    match = re.match(r"^(?:nomeia|chama|marca) a aba (\d+) (?:como|de) (.+)$", normalized)
    if match:
        say("Aba marcada." if navegacao.label_tab(int(match.group(1)), match.group(2))
            else "Essa aba não existe.")
        return True
    if re.search(r"\bresum\w* (?:a |essa |esta )?pagina\b", normalized):
        say(navegacao.summarize_page())
        return True
    if re.search(r"\bapag\w* (?:o )?historico do navegador\b", normalized):
        say(f"Histórico do navegador da Betty apagado ({navegacao.clear_history()} registros).")
        return True
    if re.search(r"\bhistorico do navegador\b|\bo que (?:eu )?pesquisei\b", normalized):
        visitas = navegacao.history(6)
        buscas = navegacao.searches(5)
        if not visitas and not buscas:
            say(f"Não há histórico (modo: {navegacao.history_mode()}).")
        else:
            say("Pesquisas: " + (", ".join(buscas) or "nenhuma") + ". Páginas: " +
                "; ".join(f"{v['titulo'] or v['url']}" for v in visitas))
        return True
    if re.search(r"\bsalv\w* (?:a )?sessao\b", normalized):
        say(f"Sessão salva com {navegacao.save_session()} aba(s).")
        return True
    if re.search(r"\brestaur\w* (?:a )?sessao\b", normalized):
        quantas = navegacao.restore_session()
        say(f"Reabri {quantas} aba(s)." if quantas else "Não há sessão salva.")
        return True
    if re.search(r"\b(?:downloads recentes|o que (?:eu )?baixei|o que a betty baixou)\b", normalized):
        arquivos = navegacao.recent_downloads()
        say("Downloads das últimas 24 h: " + "; ".join(f"{p.name} ({c})" for p, c in arquivos[:8])
            if arquivos else "Nenhum download recente na pasta da Betty.")
        return True
    if re.search(r"\borganiz\w* (?:os )?downloads da betty\b", normalized):
        movidos = navegacao.organize_downloads()
        say(f"Organizei {len(movidos)} download(s) por tipo." if movidos else "Nada para organizar.")
        return True
    return False
