"""Área de transferência por voz/texto.

- "copie a versão mais recente do python pra clipboard" → pesquisa, extrai
  só o valor e copia (wl-copy, ou alternativa).
- "copia 'texto literal' para a área de transferência" → copia o texto.
- "copia isso" / "copia a última resposta" → copia a última resposta.
- "procure a versão mais recente do firefox e cole aqui" → pesquisa, copia e
  aperta Ctrl+V na janela em foco (se houver wtype/ydotool/xdotool).
- "o que tem na área de transferência" / "lê o clipboard" (wl-paste).
- "resume/traduz/explica/corrige o que eu copiei".
- "limpa a área de transferência".

O que vem da web e é colado sozinho vira uma linha só, sem caracteres de
controle (um Enter num terminal em foco executaria algo). O conteúdo lido
nunca é registrado em log nem vira comando.
"""

from __future__ import annotations

import re

_CLIP = r"(?:o |a )?(?:clipboard|area de transferencia|transferencia)"
_COPY = re.compile(rf"^(?:copi[ae]r?|coloc[ae]r?|bot[ae]r?|mand[ae]r?|salv[ae]r?)\s+(.+?)\s+"
                   rf"(?:pra|para|pro|na|no|em)\s+{_CLIP}$")
_COPY_LAST = re.compile(r"^(?:copi[ae]r?)\s+(?:isso|isto|essa resposta|a ultima resposta|o que voce (?:disse|falou))$")
_SEARCH_PASTE = re.compile(r"^(?:procur[ae]r?|pesquis[ae]r?|busc[ae]r?|ach[ae]r?|ve|veja|descobr[ea]r?)\s+(.+?)\s+"
                           r"e\s+(?:col[ae]r?|cola)(?:\s+(?:aqui|ali|ai|no campo|onde (?:eu )?estou))?$")
_READ = re.compile(rf"^(?:o que (?:tem|esta|ha) n[ao]\s+{_CLIP}|(?:le|leia|ler|mostr[ae]|fal[ae])\s+{_CLIP}"
                   rf"|(?:le|leia|ler) o que (?:eu )?copiei)$")
_PROCESS = re.compile(r"^(resum\w*|traduz\w*|tradu\w*|expli\w*|corrig\w*)\s+(?:o que (?:eu )?copiei|"
                      rf"(?:o texto )?d[ao]\s+{_CLIP}|o texto copiado)$")
_CLEAR = re.compile(rf"^(?:limp[ae]r?|apag[ae]r?|esvazi[ae]r?)\s+{_CLIP}$")
_QUOTED = re.compile(r"""^["'“‘](.+)["'”’]$""")


def _clipboard():
    from ..skills import clipboard

    return clipboard


def _lookup(b, query: str) -> str:
    """Pesquisa e devolve só o valor (ou "" se não achar)."""
    from ..qwen import short_answer

    try:
        results = b.search_web(query) or []
    except Exception as error:
        b.log_event("clipboard_search_failed", level=40, error=type(error).__name__)
        return ""
    if not results:
        return ""
    try:
        return short_answer(query, results)
    except RuntimeError:
        return ""


def _last_answer(b) -> str:
    for line in reversed(getattr(b, "history", []) or []):
        if line.startswith("Betty: "):
            return line[len("Betty: "):]
    return ""


def _say(b, texto):
    b.responder(texto, personalizar=False)


def _copy(b, texto: str, descricao: str) -> bool:
    clip = _clipboard()
    try:
        clip.copy(texto)
    except clip.ClipboardError as error:
        _say(b, f"Não consegui copiar: {error}.")
        return False
    b.log_event("clipboard_copied", length=len(texto))
    _say(b, descricao)
    return True


def handle_text(b, comando, normalized) -> bool:
    texto = re.sub(r"^betty\s+", "", normalized).strip(" .!?")
    if not any(w in texto for w in ("clipboard", "transferencia", "copi", "cole", "cola")):
        return False

    if _CLEAR.match(texto):
        _copy(b, "", "Área de transferência limpa.")
        return True

    if _COPY_LAST.match(texto):
        ultima = _last_answer(b)
        if not ultima:
            _say(b, "Ainda não respondi nada nesta sessão para copiar.")
        else:
            _copy(b, ultima, "Copiei a minha última resposta.")
        return True

    match = _COPY.match(texto)
    if match:
        # Texto literal entre aspas: usa o comando original (com maiúsculas/acentos).
        original = re.search(r"""["'“‘](.+?)["'”’]""", comando or "")
        if original:
            _copy(b, original.group(1), "Copiado.")
            return True
        pedido = match.group(1)
        if _QUOTED.match(pedido):
            _copy(b, _QUOTED.match(pedido).group(1), "Copiado.")
            return True
        if pedido in {"isso", "isto", "a resposta", "a ultima resposta"}:
            ultima = _last_answer(b)
            if ultima:
                _copy(b, ultima, "Copiei a minha última resposta.")
            else:
                _say(b, "Ainda não respondi nada nesta sessão para copiar.")
            return True
        print(f"[Betty] Pesquisando para copiar: {pedido}")
        valor = _lookup(b, pedido)
        if not valor:
            _say(b, "Não achei uma resposta confiável para copiar.")
            return True
        _copy(b, valor, f"Copiei: {valor}")
        return True

    match = _SEARCH_PASTE.match(texto)
    if match:
        pedido = match.group(1)
        print(f"[Betty] Pesquisando para colar: {pedido}")
        clip = _clipboard()
        valor = clip.single_line(_lookup(b, pedido))
        if not valor:
            _say(b, "Não achei uma resposta confiável para colar.")
            return True
        try:
            clip.copy(valor)
        except clip.ClipboardError as error:
            _say(b, f"Achei {valor}, mas não consegui copiar: {error}.")
            return True
        if clip.paste_into_focus():
            _say(b, f"Colei: {valor}")
        else:
            _say(b, f"{valor} — está na área de transferência, é só apertar Ctrl+V "
                    "(para eu colar sozinha, instale o wtype ou o ydotool).")
        return True

    if _READ.match(texto):
        clip = _clipboard()
        try:
            conteudo = clip.paste()
        except clip.ClipboardError as error:
            _say(b, f"Não consegui ler a área de transferência: {error}.")
            return True
        if not conteudo.strip():
            _say(b, "A área de transferência está vazia (ou não tem texto).")
        elif len(conteudo) > 600:
            _say(b, f"Tem um texto de {len(conteudo)} caracteres. Começa assim: {conteudo[:300].strip()}…")
        else:
            _say(b, f"Na área de transferência: {conteudo.strip()}")
        return True

    match = _PROCESS.match(texto)
    if match:
        verbo = match.group(1)
        tarefa = ("resumir" if verbo.startswith("resum") else "traduzir" if verbo.startswith("tradu")
                  else "explicar" if verbo.startswith("expli") else "corrigir")
        clip = _clipboard()
        try:
            conteudo = clip.paste()
        except clip.ClipboardError as error:
            _say(b, f"Não consegui ler a área de transferência: {error}.")
            return True
        if not conteudo.strip():
            _say(b, "A área de transferência está vazia.")
            return True
        from ..qwen import process_text

        try:
            resultado = process_text(tarefa, conteudo)
        except RuntimeError:
            _say(b, "O modelo local não está disponível agora.")
            return True
        if tarefa == "corrigir":
            try:
                clip.copy(resultado)
                resultado += " (o texto corrigido já está na área de transferência)"
            except clip.ClipboardError:
                pass
        _say(b, resultado)
        return True
    return False
