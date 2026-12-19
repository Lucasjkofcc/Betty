"""Comandos de texto/voz: janelas, processos, arquivos, brilho, saúde e contexto.

Reconhecidos por frase (sem acentos), antes do roteador de IA. Organizar
downloads pede confirmação antes de mover qualquer arquivo.
"""

from __future__ import annotations

import re
import time

ORGANIZE_CONFIRMATION_SECONDS = 120


def _say(b, texto):
    b.responder(texto, personalizar=False)


def _list(items, limit=8):
    items = list(items)
    extra = f" e mais {len(items) - limit}" if len(items) > limit else ""
    return "; ".join(str(item) for item in items[:limit]) + extra


# --- janelas -----------------------------------------------------------------

_WINDOW_VERBS = {
    "maximiza": "maximizar", "maximizar": "maximizar", "minimiza": "minimizar",
    "minimizar": "minimizar", "restaura": "restaurar", "restaurar": "restaurar",
    "foca": "focar", "focar": "focar", "alterna": "focar", "alternar": "focar",
    "muda": "focar", "vai": "focar",
}
_WINDOW_ACTION = re.compile(
    r"^(?:betty\s+)?(maximiza\w*|minimiza\w*|restaura\w*|foca\w*|alterna\w*|muda\w*|vai)\s+"
    r"(?:(?:para|pra)\s+)?(?:a\s+)?(?:janela\s+)?(?:(?:do|da|de|no|na)\s+)?(.+)$"
)


def _windows(b, normalized):
    from .. import sistema_operacional as so

    if re.search(r"\b(?:quais|lista\w*|mostra\w*)\b.*\bjanelas\b|^janelas( abertas)?$", normalized):
        janelas = so.list_windows()
        if janelas is None:
            _say(b, so.no_window_backend_message())
        elif not janelas:
            _say(b, "Não há janelas abertas.")
        else:
            _say(b, "Janelas: " + _list(f"{w.app or '?'} — {w.title[:60]}" for w in janelas))
        return True
    if re.search(r"\bjanela (?:ativa|atual)\b", normalized):
        janela = so.active_window()
        if janela is None:
            _say(b, so.no_window_backend_message() if so.window_backend() is None
                 else "Não identifiquei a janela ativa.")
        else:
            _say(b, f"A janela ativa é {janela.app}: {janela.title[:80]}.")
        return True
    if re.search(r"\b(?:workspaces?|areas de trabalho)\b", normalized):
        espacos = so.workspaces()
        _say(b, so.no_window_backend_message() if espacos is None
             else "Áreas de trabalho: " + _list(espacos))
        return True
    if re.search(r"\bmonitor(?:es)?\b.*\b(?:conectados?|ligados?)\b|^monitores$", normalized):
        telas = so.monitors()
        _say(b, "Monitores conectados: " + _list(telas) if telas
             else "Não consegui ler os monitores conectados.")
        return True
    match = _WINDOW_ACTION.match(normalized)
    if match and ("janela" in normalized or match.group(1).startswith(("maximiz", "minimiz", "restaur"))):
        verb = next((v for k, v in _WINDOW_VERBS.items() if match.group(1).startswith(k)), "focar")
        _say(b, so.window_action(verb, match.group(2).strip()))
        return True
    return False


# --- processos, saúde e contexto ---------------------------------------------

def _processes(b, normalized):
    from .. import sistema_operacional as so

    if re.search(r"\b(?:o que|quem|qual programa)\b.*\b(?:pesando|consumindo|gastando|usando)\b"
                 r"|\bprocessos?\b.*\b(?:pesados?|consomem|mais)\b|^processos$", normalized):
        by_cpu, by_ram = so.top_processes(5)
        cpu = _list(f"{info.name} {pct:.0f}%" for info, pct in by_cpu[:5])
        ram = _list(f"{info.name} {info.rss_mb:.0f} MiB" for info in by_ram[:5])
        _say(b, f"Mais CPU agora: {cpu}. Mais RAM: {ram}.")
        return True
    if re.search(r"\b(?:travad\w*|congelad\w*|zumbis?)\b", normalized):
        presos = so.stuck_processes()
        _say(b, "Processos presos ou zumbis: " + _list(f"{p.name} (pid {p.pid})" for p in presos)
             if presos else "Não encontrei processos travados pelo kernel. Se um app não responde "
             "na tela, posso tentar fechá-lo com segurança.")
        return True
    match = re.search(r"\b(?:o|a)?\s*(\w[\w .+-]*?)\s+(?:esta|ta)\s+abert[oa]\b", normalized)
    if match and not re.search(r"\b(?:janela|navegador da betty)\b", normalized):
        nome = match.group(1).strip()
        _say(b, f"Sim, {nome} está aberto." if so.process_running(nome)
             else f"Não encontrei {nome} em execução.")
        return True
    match = re.match(r"^(?:fecha|feche|encerra)\s+(?:o|a)?\s*(.+?)\s+com seguranca$", normalized)
    if match:
        pedidos, fechados = so.close_gracefully(match.group(1))
        if not pedidos:
            _say(b, f"Não encontrei {match.group(1)} em execução.")
        else:
            _say(b, f"Pedi para {pedidos} processo(s) fecharem; {fechados} fecharam. "
                 + ("" if fechados == pedidos else "Os outros talvez estejam esperando você salvar algo."))
        return True
    if re.search(r"\b(?:pc|computador|sistema|notebook)\b.*\blent\w*\b|\bdiagnostico de lentidao\b",
                 normalized):
        from ..monitoramento import diagnose_slowness

        _say(b, " ".join(diagnose_slowness()))
        return True
    if re.search(r"\b(?:saude|relatorio)\b.*\b(?:pc|computador|sistema|maquina)\b|^saude do pc$",
                 normalized):
        from ..monitoramento import health_report

        _say(b, health_report())
        return True
    if re.search(r"\bo que (?:eu )?(?:to|estou) fazendo\b|^contexto$", normalized):
        from ..contexto import current_context

        _say(b, "Pelo que vejo, você está " + current_context(use_cache=False).describe() + ".")
        return True
    return False


def _brightness(b, normalized):
    if "brilho" not in normalized:
        return False
    from .. import sistema_operacional as so

    atual = so.brightness_percent()
    match = re.search(r"(\d{1,3})\s*(?:%|por ?cento)?", normalized)
    numero = int(match.group(1)) if match else None
    subir = re.search(r"\b(?:aumenta|sobe|mais)\b", normalized)
    descer = re.search(r"\b(?:diminui|abaixa|baixa|menos)\b", normalized)
    if (subir or descer) and atual is not None:
        passo = numero if numero is not None else 15
        _say(b, so.set_brightness(atual + passo if subir else atual - passo))
    elif numero is not None:
        _say(b, so.set_brightness(numero))
    else:
        _say(b, f"O brilho está em {atual}%." if atual is not None
             else "Não encontrei controle de brilho nesta tela.")
    return True


# --- arquivos ----------------------------------------------------------------

def _paths(paths, limit=6):
    from pathlib import Path

    home = Path.home()
    return _list((str(p).replace(str(home), "~", 1) for p in paths), limit)


def _files(b, normalized, comando):
    from .. import arquivos

    try:
        match = re.search(r"\b(?:arquivos?|documentos?)\b.*\b(?:com o texto|que (?:tenham|contem|"
                          r"contenham|falam de)|contendo|com)\s+[\"']?(.{3,80}?)[\"']?$", normalized)
        if match and re.search(r"\b(?:procura|acha|encontra|busca|quais)\w*\b", normalized):
            achados = arquivos.find_by_content(match.group(1), "~")
            _say(b, f"Achei em: {_paths(achados)}." if achados
                 else "Não achei arquivos de texto com isso na sua pasta pessoal.")
            return True
        match = re.match(r"^(?:procura|acha|encontra|busca)\w*\s+(?:o\s+)?arquivo\s+(.+)$", normalized)
        if match:
            achados = arquivos.find_by_name(match.group(1))
            _say(b, f"Encontrei: {_paths(achados)}." if achados else "Não encontrei esse arquivo.")
            return True
        if re.search(r"\barquivos? duplicad\w*\b", normalized):
            grupos = arquivos.find_duplicates()
            if not grupos:
                _say(b, "Não achei arquivos duplicados em Downloads.")
            else:
                desperdicio = sum(g[0].stat().st_size * (len(g) - 1) for g in grupos)
                _say(b, f"{len(grupos)} grupo(s) de duplicados em Downloads, "
                        f"{arquivos.human_size(desperdicio)} repetidos. Exemplo: {_paths(grupos[0])}. "
                        "Não apago nada sozinha.")
            return True
        if re.search(r"\b(?:ocupando|ocupa|usando)\b.*\bespaco\b|\bespaco (?:em disco|ocupado)\b",
                     normalized):
            maiores = arquivos.directory_sizes("~", 6)
            _say(b, "O que mais ocupa a sua pasta pessoal: " + _list(
                f"{p.name} {arquivos.human_size(size)}" for p, size in maiores))
            return True
        if re.search(r"\borganiz\w*\b.*\b(?:downloads|transferencias)\b", normalized):
            plano = arquivos.plan_downloads()
            if not plano:
                _say(b, "Não há nada para organizar em Downloads agora.")
                return True
            b.pending_files_action = (plano, time.monotonic() + ORGANIZE_CONFIRMATION_SECONDS)
            categorias = {}
            for _, destino in plano:
                categorias[destino.parent.name] = categorias.get(destino.parent.name, 0) + 1
            _say(b, f"Vou mover {len(plano)} arquivo(s): " + _list(
                f"{n} para {c}" for c, n in categorias.items()) +
                ". Nada será apagado. Responda confirmar organização ou cancelar.")
            return True
        match = re.match(r"^(?:cria|crie|criar)\s+(?:uma\s+)?pasta\s+(?:chamada\s+)?(.+)$", comando.strip(),
                         re.IGNORECASE)
        if match:
            pasta = arquivos.create_folder(match.group(1).strip().strip("\"'"))
            _say(b, f"Pasta criada: {_paths([pasta])}.")
            return True
        match = re.match(r"^(?:compacta|compacte|zipa|zipe)\s+(?:a\s+pasta\s+|o\s+arquivo\s+)?(.+)$",
                         comando.strip(), re.IGNORECASE)
        if match:
            _say(b, f"Compactado em {_paths([arquivos.compress(match.group(1).strip())])}.")
            return True
        match = re.match(r"^(?:extrai|extraia|descompacta|descompacte)\s+(?:o\s+arquivo\s+)?(.+)$",
                         comando.strip(), re.IGNORECASE)
        if match:
            _say(b, f"Extraído em {_paths([arquivos.extract(match.group(1).strip())])}.")
            return True
    except arquivos.FileError as error:
        _say(b, f"Não consegui: {error}.")
        return True
    return False


def _pending_files(b, normalized):
    if b.pending_files_action is None:
        return False
    plano, expira = b.pending_files_action
    b.pending_files_action = None
    if normalized in {"confirmar organizacao", "confirmar", "pode organizar", "sim"}:
        if time.monotonic() > expira:
            _say(b, "A confirmação expirou; nada foi movido.")
            return True
        from ..arquivos import apply_plan

        movidos = apply_plan(plano)
        _say(b, f"Organizei {len(movidos)} arquivo(s) em Downloads.")
        return True
    if normalized in {"cancelar", "cancela", "nao", "deixa"}:
        _say(b, "Organização cancelada; nada foi movido.")
        return True
    return False


_CONTEXT = re.compile(r"^(?:betty )?(?:o que (?:eu )?(?:to|estou|tou) fazendo|qual (?:e )?o (?:meu )?contexto"
                      r"|(?:me )?(?:diz|fala) o (?:meu )?contexto|contexto atual)$")


def _context(b, normalized) -> bool:
    if not _CONTEXT.match(normalized):
        return False
    from ..contexto import current_context

    ctx = current_context(use_cache=False)
    b.responder(f"Pelo que vejo daqui: {ctx.describe()}.", personalizar=False)
    return True


def handle_text(b, comando, normalized) -> bool:
    return (
        _context(b, normalized)
        or _pending_files(b, normalized)
        or _windows(b, normalized)
        or _processes(b, normalized)
        or _brightness(b, normalized)
        or _files(b, normalized, comando)
    )
