"""Atualizar o sistema e instalar pacotes (sempre com confirmação).

- "atualiza o sistema" / "atualize os pacotes" → mostra o comando
  (ex.: ``sudo apt update && sudo apt upgrade -y``) e espera
  "confirmar atualização".
- "instala o pacote vlc" / "instala o vlc e o gimp" → confere se existem e
  espera "confirmar instalação".

A execução roda em segundo plano; a Betty avisa no fim. O registro completo
fica em ``pacotes.log`` na pasta de dados.
"""

from __future__ import annotations

import re
import time

CONFIRMATION_SECONDS = 120
_UPDATE = re.compile(r"^(?:atualiz\w*|faz\w* (?:o )?update d\w*|upgrade d\w*)\s+"
                     r"(?:o |os |a |as )?(?:sistema|pacotes|programas|computador|pc|linux|distro)"
                     r"(?: (?:todo|todos|inteiro))?$")
_INSTALL = re.compile(r"^(?:instal\w*)\s+(?:o |a |os |as )?(?:pacotes?|programas?|aplicativos?|apps?)?\s*(.+)$")
_CONFIRM = {"confirmar", "confirmo", "sim", "pode", "pode ir", "pode fazer", "confirmar atualizacao",
            "confirmar instalacao", "pode instalar", "pode atualizar"}
_CANCEL = {"nao", "cancelar", "cancela", "deixa", "deixa pra la", "esquece"}
_STOPWORDS = {"o", "a", "os", "as", "e", "pacote", "pacotes", "programa", "programas", "por", "favor"}


def _say(b, texto):
    b.responder(texto, personalizar=False)


def _packages_from(text: str) -> list[str]:
    text = re.sub(r"\b(?:pra mim|para mim|por favor|no sistema|no computador|no pc)\b", " ", text)
    names = [w for w in re.split(r"[\s,]+", text) if w and w not in _STOPWORDS]
    return names


def _propose(b, kind: str, packages=()) -> None:
    from ..skills import pacotes

    try:
        plan = pacotes.make_plan(kind, packages)
    except pacotes.PackageError as error:
        _say(b, f"Não dá: {error}.")
        return
    if kind == "instalar":
        ausentes = [p for p in plan.packages if pacotes.package_exists(plan.manager, p) is False]
        if ausentes:
            _say(b, f"Não encontrei nos repositórios ({plan.manager}): {', '.join(ausentes)}. "
                    "Confira o nome do pacote.")
            return
    if plan.elevation == "indisponivel":
        _say(b, pacotes.how_to_allow(plan))
        return
    b.pending_package_action = (plan, time.monotonic() + CONFIRMATION_SECONDS)
    como = {"sudo": "com o sudo (sem pedir senha)", "pkexec": "o sistema vai abrir a janela de senha",
            "root": "como root", "nenhuma": "sem precisar de administrador"}[plan.elevation]
    frase = "confirmar atualização" if kind == "atualizar" else "confirmar instalação"
    _say(b, f"Vou rodar: {plan.display()} ({como}). Diga '{frase}' em até 2 minutos para eu começar.")


def _run_in_background(b, plan) -> None:
    from .. import features
    from ..skills import pacotes
    from ..skills.registry import safe_thread

    def job():
        with features.heavy_task("pacotes"):  # mostra "ocupada" e adia tarefas pesadas
            ok, resumo = pacotes.execute(plan)
        b.log_event("packages_finished", kind=plan.kind, manager=plan.manager, ok=ok)
        alvo = "Atualização do sistema" if plan.kind == "atualizar" else f"Instalação de {', '.join(plan.packages)}"
        _say(b, f"{alvo}: {resumo}." if ok else f"{alvo} não terminou: {resumo}.")

    safe_thread(job, name="pacotes", max_restarts=0)


def handle_pending(b, normalized: str) -> bool:
    pending = getattr(b, "pending_package_action", None)
    if pending is None:
        return False
    plan, expires = pending
    b.pending_package_action = None
    if normalized in _CANCEL:
        _say(b, "Cancelado; nada foi instalado nem atualizado.")
        return True
    if normalized not in _CONFIRM:
        return False  # outra frase: descarta a pendência e segue o roteamento normal
    if time.monotonic() > expires:
        _say(b, "A confirmação expirou; nada foi executado.")
        return True
    _say(b, "Começando. Aviso quando terminar." + (" Autentique na janela do sistema."
                                                    if plan.elevation == "pkexec" else ""))
    _run_in_background(b, plan)
    return True


def handle_text(b, comando, normalized) -> bool:
    texto = re.sub(r"^betty\s+", "", normalized)
    if handle_pending(b, texto):
        return True
    if _UPDATE.match(texto):
        _propose(b, "atualizar")
        return True
    match = _INSTALL.match(texto)
    if match and "plugin" not in texto and "avatar" not in texto:
        nomes = _packages_from(match.group(1))
        if not nomes:
            _say(b, "Qual pacote? Ex.: 'instala o pacote vlc'.")
            return True
        _propose(b, "instalar", nomes)
        return True
    return False
