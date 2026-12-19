"""Respostas a confirmações pendentes (desligar, WhatsApp, envio de formulário).

Toda ação sensível passa por aqui: o comando que a pediu só registra a
pendência; a execução acontece apenas com a frase de confirmação, dentro do
prazo. Qualquer outra frase descarta a pendência.
"""

from __future__ import annotations

import time

from . import normalize

_CANCEL = {"nao", "cancelar", "cancela", "nunca", "deixa"}


def handle_critical(b, comando) -> bool:
    if b.pending_critical_action is None:
        return False
    action, expires_at = b.pending_critical_action
    normalized = normalize(comando)

    if time.monotonic() > expires_at:
        b.pending_critical_action = None
        if normalized in {"confirmar desligamento", "confirmar reinicializacao"}:
            b.responder(
                b.finalizar_resposta("A confirmação expirou; nenhuma ação foi executada."),
                personalizar=False,
            )
            return True
        return False

    expected = {
        "POWEROFF": "confirmar desligamento",
        "REBOOT": "confirmar reinicializacao",
    }[action]
    if normalized == expected:
        b.pending_critical_action = None
        b.poweroff() if action == "POWEROFF" else b.reboot()
        return True

    if normalized in _CANCEL | {"pare", "sair", "desativar"}:
        b.pending_critical_action = None
        b.responder(b.finalizar_resposta("Ação cancelada."), personalizar=False)
        return True

    b.pending_critical_action = None
    return False


def handle_whatsapp(b, comando) -> bool:
    if b.pending_whatsapp_action is None:
        return False
    prepared, expires_at = b.pending_whatsapp_action
    normalized = normalize(comando)

    if time.monotonic() > expires_at:
        b.pending_whatsapp_action = None
        b.responder(
            b.finalizar_resposta(
                "A confirmação expirou; a mensagem não foi preparada no WhatsApp."
            ),
            personalizar=False,
        )
        return True

    if normalized in {"sim", "pode enviar", "envia", "confirmar", "confirmar envio", "prosseguir"}:
        b.pending_whatsapp_action = None
        try:
            sent = b.send_whatsapp_prepared(prepared)
        except b.WhatsAppError as error:
            b.responder(f"Não consegui concluir o envio no WhatsApp: {error}")
            return True
        b.responder(f"Mensagem enviada para {sent['contact']}, eu diria.", personalizar=False)
        return True

    if normalized in _CANCEL:
        b.pending_whatsapp_action = None
        b.responder(
            b.finalizar_resposta("Mensagem cancelada; nada foi enviado."),
            personalizar=False,
        )
        return True

    b.pending_whatsapp_action = None
    return False


def handle_browser(b, comando) -> bool:
    if b.pending_browser_action is None:
        return False
    if len(b.pending_browser_action) == 3:
        selector, expires_at, expected_context = b.pending_browser_action
    else:
        selector, expires_at = b.pending_browser_action
        expected_context = None

    if expected_context is not None:
        try:
            current_context = f"{b.get_current_url()} | {b.get_page_title()}"
        except Exception:
            current_context = ""
        if current_context != expected_context:
            b.pending_browser_action = None
            b.responder(
                b.finalizar_resposta(
                    "A página mudou antes da confirmação; a ação não foi executada."
                ),
                personalizar=False,
            )
            return True

    normalized = normalize(comando)
    if time.monotonic() > expires_at:
        b.pending_browser_action = None
        b.responder(
            b.finalizar_resposta("A confirmação expirou; o formulário não foi enviado."),
            personalizar=False,
        )
        return True

    if normalized in {"sim", "confirmar", "confirmar envio", "prosseguir", "enviar"}:
        b.pending_browser_action = None
        b.responder("Formulário enviado." if b.submit_form(selector) else "Não encontrei o formulário.")
        return True

    if normalized in _CANCEL:
        b.pending_browser_action = None
        b.responder(b.finalizar_resposta("Envio cancelado."), personalizar=False)
        return True

    b.pending_browser_action = None
    return False


def handle_browser_click(b, comando) -> bool:
    if b.pending_browser_click is None:
        return False
    kind, target, expires_at, expected_context = b.pending_browser_click
    b.pending_browser_click = None
    normalized = normalize(comando)
    if normalized not in {"confirmar clique", "confirmar", "sim", "pode clicar"}:
        if normalized in _CANCEL:
            b.responder(b.finalizar_resposta("Clique cancelado."), personalizar=False)
            return True
        return False
    if time.monotonic() > expires_at:
        b.responder(b.finalizar_resposta("A confirmação expirou; não cliquei."), personalizar=False)
        return True
    try:
        current = f"{b.get_current_url()} | {b.get_page_title()}"
    except Exception:
        current = ""
    if expected_context and current != expected_context:
        b.responder(b.finalizar_resposta("A página mudou antes da confirmação; não cliquei."),
                    personalizar=False)
        return True
    ok = b.click_text(target) if kind == "texto" else b.click_element(target)
    b.responder("Clique realizado." if ok else "Não encontrei o elemento.")
    return True
