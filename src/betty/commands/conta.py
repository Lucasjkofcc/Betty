"""Comandos de texto fixos: ajuda, conta Supabase, sincronização e recursos.

São reconhecidos antes do roteador de IA, por frase exata.
"""

from __future__ import annotations

import getpass

HELP_TEXT = (
    "Comandos disponíveis: cadastro, login, logout, status supabase, sync, ajuda; "
    "recursos, proteção, proteção ativar, proteção desativar, proteção limites; "
    "janelas, processos, saúde do pc, tarefas."
)


def _say(b, texto):
    b.responder(texto, personalizar=False)


def is_login_command(normalized) -> bool:
    return any(
        normalized == word or normalized.startswith(word + " ") for word in ("login", "cadastro")
    )


def _supabase_status(b):
    try:
        from ..sync_service import detailed_status

        status = detailed_status()
        if not status["configured"]:
            _say(b, "Supabase indisponível: configuração não definida.")
            return
        _say(
            b,
            f"Conexão: {status['connection']}; autenticação: "
            f"{'conectada' if status['authenticated'] else 'desconectada'}; "
            f"conta: {status['email'] or 'indisponível'}; "
            f"dispositivo: {status['device_id']}; "
            f"pendentes: {status['pending']}; "
            f"última sincronização: {status['last_success'] or 'indisponível'}; "
            f"último erro: {status['last_error'] or 'nenhum'}.",
        )
    except Exception as error:
        _say(b, f"Não foi possível consultar o Supabase: {error}")


def _resource_status(b, kind):
    try:
        status = b._resource_monitor.status() if b._resource_monitor is not None else None
        if not status:
            _say(b, "Monitoramento de recursos indisponível.")
        elif not status["available"]:
            _say(b, status["error"] or "Monitoramento de recursos indisponível.")
        elif kind == "recursos":
            last = status["last"]
            _say(
                b,
                "Sistema: "
                f"CPU {last.get('cpu_global', 'indisponível')}%, "
                f"RAM {last.get('ram_global', 'indisponível')}%; "
                f"Betty: CPU {last.get('cpu_betty', 'indisponível')}%, "
                f"RAM {last.get('ram_betty_percent', 'indisponível')}%.",
            )
        else:
            limits = status["limits"]
            _say(
                b,
                f"Proteção {'ativada' if status['enabled'] else 'desativada'}; "
                f"CPU global {limits['cpu_global']}%; RAM global {limits['ram_global']}%; "
                f"RAM da Betty {limits['ram_betty']}%; CPU da Betty {limits['cpu_betty']}%; "
                f"duração crítica {status['critical_seconds']} s.",
            )
    except Exception as error:
        alvo = "os recursos" if kind == "recursos" else "a proteção"
        _say(b, f"Não foi possível consultar {alvo}: {error}")


def _set_protection(b, enabled):
    if b._resource_monitor is None:
        _say(b, "Monitoramento de recursos indisponível.")
        return
    b._resource_monitor.set_enabled(enabled)
    _say(b, "Proteção automática ativada." if enabled
         else "Proteção automática desativada; monitoramento continuará ativo.")


def _sync_status(b):
    try:
        from ..sync_service import get_sync

        client, engine = get_sync()
        status = engine.status()
        account = "conectada" if client and client.is_connected() else "desconectada"
        _say(b, f"Conta {account}; dispositivo {status['device_id']}; "
                f"{status['pending']} operação(ões) pendente(s).")
    except Exception as error:
        _say(b, f"Não consegui consultar a sincronização: {error}")


def _sync_now(b):
    try:
        from ..sync_service import get_sync, synchronization_collections

        client, engine = get_sync()
        if not client or not client.is_connected():
            _say(b, "Faça login na conta antes de sincronizar.")
            return
        result = engine.synchronize(synchronization_collections())
        _say(b, f"Sincronização concluída: {result['sent']} enviadas "
                f"e {result['received']} recebidas.")
    except Exception as error:
        _say(b, f"A sincronização continua disponível offline: {error}")


def _logout(b):
    try:
        from ..sync_service import get_sync, set_authenticated_client

        client, _ = get_sync()
        if client:
            client.disconnect()
            set_authenticated_client(client)
        _say(b, "Conta desconectada.")
    except Exception as error:
        _say(b, f"Não consegui desconectar a conta: {error}")


def _login(b, comando, normalized):
    # Senha nunca por Discord/remoto: só no terminal, com getpass.
    if getattr(b._output, "sink", None) is not None:
        _say(b, "Login e cadastro só pelo terminal; não vou pedir senha pelo Discord.")
        return
    parts = comando.strip().split(maxsplit=2)
    email = parts[1].strip() if len(parts) >= 2 else ""
    if not email:
        email = input("E-mail: ").strip()
    if not email:
        _say(b, "É necessário informar um e-mail.")
        return
    password = getpass.getpass("Senha: ")
    if not password:
        _say(b, "É necessário informar uma senha.")
        return
    try:
        from ..supabase import SupabaseClient

        client = SupabaseClient()
        if normalized.startswith("cadastro"):
            client.sign_up(email, password)
            _say(b, "Cadastro solicitado; confirme o e-mail se necessário.")
        else:
            client.sign_in(email, password)
            from ..sync_service import set_authenticated_client

            set_authenticated_client(client)
            _say(b, "Login concluído.")
    except Exception as error:
        _say(b, f"Falha de conta: {error}")


_FIXED = {
    "ajuda": lambda b: _say(b, HELP_TEXT),
    "help": lambda b: _say(b, HELP_TEXT),
    "comandos": lambda b: _say(b, HELP_TEXT),
    "status supabase": _supabase_status,
    "estado supabase": _supabase_status,
    "recursos": lambda b: _resource_status(b, "recursos"),
    "uso de recursos": lambda b: _resource_status(b, "recursos"),
    "protecao": lambda b: _resource_status(b, "protecao"),
    "protecao limites": lambda b: _resource_status(b, "protecao"),
    "protecao ativar": lambda b: _set_protection(b, True),
    "protecao desativar": lambda b: _set_protection(b, False),
    "status sync": _sync_status,
    "estado sync": _sync_status,
    "estado da sincronizacao": _sync_status,
    "sync": _sync_now,
    "sincronizar": _sync_now,
    "sincronizar agora": _sync_now,
    "sincronizacao agora": _sync_now,
    "logout": _logout,
    "sair da conta": _logout,
    "desconectar conta": _logout,
}


def handle_text(b, comando, normalized) -> bool:
    """Trata comandos fixos de texto; ``normalized`` vem sem acentos."""
    handler = _FIXED.get(normalized)
    if handler is not None:
        handler(b)
        return True
    if is_login_command(normalized):
        _login(b, comando, normalized)
        return True
    return False
