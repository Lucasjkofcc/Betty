"""WhatsApp: frases naturais de envio e ações do roteador."""

from __future__ import annotations

import re
import time

WHATSAPP_CONFIRMATION_SECONDS = 60

_SEND_PHRASE = re.compile(
    r"^\s*(?:por favor\s+)?(?:manda(?:r)?|mande|envia(?:r)?|envie)\s+(.+?)\s+"
    r"(?:(?:para|pra)\s+(?:(?:o|a)\s+)?|pro\s+)(.+?)"
    r"(?:\s+(?:no|na)\s+whatsapp)?\s*[.!?]*\s*$",
    flags=re.IGNORECASE,
)


def _prepare(b, contact, message, *, personalizar):
    """Prepara a mensagem e pede confirmação; nada é enviado aqui."""
    try:
        prepared = b.prepare_whatsapp_message(contact, message)
    except b.WhatsAppError as error:
        b.responder(str(error), personalizar=personalizar)
        return
    if prepared.get("status") == "ambiguous":
        b.responder(
            "Há mais de um contato possível: "
            + ", ".join(prepared["contacts"])
            + ". Diga o nome completo.",
            personalizar=personalizar,
        )
        return
    b.pending_whatsapp_action = (
        prepared,
        time.monotonic() + b.WHATSAPP_CONFIRMATION_SECONDS,
    )
    b.responder(
        f"Vou preparar para {prepared['contact']}: '{prepared['message']}'. "
        "Posso abrir o WhatsApp?",
        personalizar=False,
    )


def handle_natural_command(b, comando) -> bool:
    """Frases simples de envio, sem perguntar ao modelo para onde mandar."""
    match = _SEND_PHRASE.match(comando)
    if not match:
        return False
    message, contact = (part.strip() for part in match.groups())
    if not message or not contact:
        return False
    _prepare(b, contact, message, personalizar=False)
    return True


def _find_contact(b, acao, comando, contexto):
    name = acao.partition("|")[2].strip()
    try:
        matches = b.search_whatsapp_contacts(name)
    except b.WhatsAppError as error:
        b.responder(f"Não consegui pesquisar no WhatsApp Web: {error}")
        return
    if not matches:
        b.responder(f"Não encontrei {name} nos contatos/conversas do WhatsApp Web.")
    else:
        b.responder(f"Primeiro contato encontrado no WhatsApp: {matches[0]}.")


def _add_contact(b, acao, comando, contexto):
    _, name, phone = acao.split("|", 2)
    try:
        contact = b.add_contact(name, phone)
    except b.WhatsAppError as error:
        b.responder(f"Não consegui cadastrar o contato: {error}")
    else:
        b.responder(f"Contato {contact['name']} cadastrado.")


def _prepare_action(b, acao, comando, contexto):
    parts = acao.split("|", 2)
    if len(parts) != 3:
        b.responder("Informe o contato e a mensagem.")
        return
    _prepare(b, parts[1], parts[2], personalizar=True)


def _status(b, acao, comando, contexto):
    status = b.whatsapp_status()
    b.responder(
        "O WhatsApp Web usa busca nativa em Chrome/Edge; "
        f"{status['optional_contacts']} contato(s) opcional(is) cadastrado(s)."
    )


def _disconnect(b, acao, comando, contexto):
    b.responder(
        "Não guardo sessão nem senha do WhatsApp. "
        "Saia da conta diretamente no WhatsApp Web quando desejar."
    )


ACTIONS = {
    "WHATSAPP_STATUS": _status,
    "WHATSAPP_DISCONNECT": _disconnect,
}

PREFIXES = [
    ("WHATSAPP_FIND_CONTACT|", _find_contact),
    ("WHATSAPP_ADD_CONTACT|", _add_contact),
    ("WHATSAPP_PREPARE|", _prepare_action),
]
