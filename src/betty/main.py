import time
import threading
import random
import sys
import queue
import re
import unicodedata
import sqlite3
import getpass
from .platform import is_android

if is_android():
    from .skills import (
        get_time,
        create_reminder,
        list_today_reminders,
        list_pending_reminders,
        complete_reminder,
    )
else:
    from .skills import (
        battery_check,
        get_battery,
        has_battery,
        speak,
        listen_for_command,
        MicrophoneError,
        WakeWordConfigurationError,
        get_time,
        cpu_info,
        uptime_info,
        volume_now,
        volume_up,
        volume_down,
        mute,
        open_program,
        open_steam_game,
        search_web,
        poweroff,
        reboot,
        calcular,
        ocr,
        analyze_screen,
        facial_check,
        get_temperature,
        create_reminder,
        list_today_reminders,
        list_pending_reminders,
        complete_reminder,
        monitor_reminders,
        pausar_temporario,
        retomar_temporario,
        proxima_media,
        anterior_media,
        audio_queue,
        monitor_attention,
        monitor_mouse_activity,
        mouse_active_within,
        set_facial_check_enabled,
        monitor_spelling,
        register_interaction,
        initialize_application_index,
        stop_application_index,
        WhatsAppError,
        add_contact,
        remove_contact,
        resolve_contact,
        prepare_whatsapp_message,
        open_whatsapp_url,
        send_whatsapp_prepared,
        whatsapp_status,
        media_status,
        media_play,
        media_pause,
        media_resume,
        media_next,
        media_previous,
    )

# Importamos o is_speaking para sincronização apenas no desktop.
if not is_android():
    from .skills.tts import is_speaking

from .qwen import (
    analyze_screen,
    classify,
    comentar_tela,
    summarize_search,
    conversar,
    personalizar_resposta,
    finalizar_resposta,
    set_complaints_enabled,
)

from .memory import save_memory, get_memory
from .reminder_parser import parse_simple_reminder

history = []
_active_user_thread_id = None
print("[Betty] iniciada, eu diria")

modo_voz = True
task_in_progress = threading.Event()
screen_task_in_progress = threading.Event()
voice_listener_active = threading.Event()
stop_voice_listener = threading.Event()
voice_listener_thread = None
voice_commands = queue.Queue()
text_commands = queue.Queue()
shutdown_requested = threading.Event()
battery_available = False
pending_critical_action = None
CRITICAL_CONFIRMATION_SECONDS = 60
pending_whatsapp_action = None
WHATSAPP_CONFIRMATION_SECONDS = 60
session_attention_enabled = True
session_screen_complaints_enabled = True
_resource_monitor = None


def _append_history(role, texto):
    normalized = re.sub(r"\s+", " ", texto).strip()
    if normalized:
        history.append(f"{role}: {normalized}")
        del history[:-20]


def _history_context():
    return "\n".join(history[-20:])



def responder(texto, *, personalizar=True, fala=None):
    if texto is None:
        return
    resposta = personalizar_resposta(texto) if personalizar else texto
    if _active_user_thread_id == threading.get_ident():
        _append_history("Betty", resposta)
    print(f"[Betty] {resposta}")

    pausar_temporario()

    try:
        speak(fala if fala is not None else resposta)
    finally:
        retomar_temporario()

def monitor(*, check_battery: bool):
    while True:
        bateria = battery_check() if check_battery else None

        if bateria:
            print(f"[Betty] {bateria}")
            speak(bateria)

        time.sleep(40)


def monitor_screen():
    while True:
        time.sleep(random.randint(10 * 60, 30 * 60))
        if not session_screen_complaints_enabled:
            continue

        screen_task_in_progress.set()
        try:
            descricao = analyze_screen()
            if not descricao:
                print("[Betty] A análise da tela não retornou uma descrição.")
                continue

            responder(comentar_tela(descricao), personalizar=False)
        except Exception as error:
            print(f"[Betty] Erro ao analisar a tela: {error}")
        finally:
            screen_task_in_progress.clear()

def _is_pause_media_command(comando):
    normalized = unicodedata.normalize("NFD", comando.casefold())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    words = set(re.findall(r"\w+", normalized))

    return bool(words & {"pausa", "pausar", "pause", "parar", "pare"}) and bool(
        words & {"musica", "som", "midia", "spotify", "player"}
    )


def _handle_pending_critical_action(comando):
    global pending_critical_action
    if pending_critical_action is None:
        return False

    action, expires_at = pending_critical_action
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    normalized = normalized.strip(" \t.,!?;:")

    if time.monotonic() > expires_at:
        pending_critical_action = None
        if normalized in {
            "confirmar desligamento",
            "confirmar reinicializacao",
        }:
            responder(
                finalizar_resposta("A confirmação expirou; nenhuma ação foi executada."),
                personalizar=False,
            )
            return True
        return False

    expected_confirmation = {
        "POWEROFF": "confirmar desligamento",
        "REBOOT": "confirmar reinicializacao",
    }[action]
    if normalized == expected_confirmation:
        pending_critical_action = None
        if action == "POWEROFF":
            poweroff()
        else:
            reboot()
        return True

    if normalized in {
        "cancelar",
        "cancela",
        "nao",
        "nunca",
        "deixa",
        "pare",
        "sair",
        "desativar",
    }:
        pending_critical_action = None
        responder(finalizar_resposta("Ação cancelada."), personalizar=False)
        return True

    pending_critical_action = None
    return False


def _handle_pending_whatsapp_action(comando):
    global pending_whatsapp_action
    if pending_whatsapp_action is None:
        return False

    prepared, expires_at = pending_whatsapp_action
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    normalized = normalized.strip(" \t.,!?;:")

    if time.monotonic() > expires_at:
        pending_whatsapp_action = None
        responder(
            finalizar_resposta(
                "A confirmação expirou; a mensagem não foi preparada no WhatsApp."
            ),
            personalizar=False,
        )
        return True

    if normalized in {
        "sim",
        "pode enviar",
        "envia",
        "confirmar",
        "confirmar envio",
        "prosseguir",
    }:
        pending_whatsapp_action = None
        try:
            sent = send_whatsapp_prepared(prepared)
        except WhatsAppError as error:
            responder(f"Não consegui concluir o envio no WhatsApp: {error}")
            return True
        responder(
            f"Mensagem enviada para {sent['contact']}, eu diria.",
            personalizar=False,
        )
        return True

    if normalized in {
        "nao",
        "cancelar",
        "cancela",
        "nunca",
        "deixa",
    }:
        pending_whatsapp_action = None
        responder(
            finalizar_resposta("Mensagem cancelada; nada foi enviado."),
            personalizar=False,
        )
        return True

    pending_whatsapp_action = None
    return False


def _normalize_feature_command(comando):
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", normalized).strip(" \t.,!?;:")


def _handle_session_feature_command(comando):
    global session_attention_enabled, session_screen_complaints_enabled

    normalized = _normalize_feature_command(comando)
    disable_marker = re.search(
        r"\b(?:desativ(?:a|ar|e)|desliga|pare|para|off|desabilit(?:a|ar|e)|"
        r"não (?:faça|faca|reclame)|nao (?:faca|reclame)|stop|disable)\b",
        normalized,
    )
    enable_marker = re.search(
        r"\b(?:reativ(?:a|ar|e)|ativ(?:a|ar|e)|liga|habilit(?:a|ar|e)|"
        r"on|start|enable)\b",
        normalized,
    )
    if not disable_marker and not enable_marker:
        return False

    enabling = bool(enable_marker) and not bool(disable_marker)

    if re.search(
        r"(?:face\s*check|facial(?:\s*check)?|deteccao\s+facial|"
        r"reconhecimento\s+facial|biometria\s+facial|camera\s+facial)",
        normalized,
    ):
        set_facial_check_enabled(enabling)
        responder(
            finalizar_resposta(
                "Detecção facial ativada." if enabling
                else "Detecção facial desativada."
            ),
            personalizar=False,
        )
        return True

    if re.search(
        r"(?:reclama(?:cao|coes)?|comentarios?|complaints?|screen\s+comments?)."
        r"{0,30}(?:tela|janela|screen)|"
        r"(?:tela|janela|screen).{0,30}"
        r"(?:reclama(?:cao|coes)?|comentarios?|complaints?|screen\s+comments?)",
        normalized,
    ):
        session_screen_complaints_enabled = enabling
        responder(
            finalizar_resposta(
                "Comentários periódicos da tela ativados." if enabling
                else "Comentários periódicos da tela desativados nesta sessão."
            ),
            personalizar=False,
        )
        return True

    if re.search(
        r"(?:reclama(?:cao|coes)?|reclam(?:ar|ando)|comentarios?).{0,30}"
        r"(?:tempo\s+em\s+tempo|periodic(?:a|o)|de\s+vez\s+em\s+quando|"
        r"eventualmente|de\s+tempo\s+em\s+tempo|intervalos?|periodicamente)",
        normalized,
    ):
        session_attention_enabled = enabling
        responder(
            finalizar_resposta(
                "Reclamações periódicas ativadas." if enabling
                else "Reclamações periódicas desativadas nesta sessão."
            ),
            personalizar=False,
        )
        return True

    if re.search(
        r"\b(?:reclama(?:cao|coes)?|reclamacoes|reclamacao|complaints?|"
        r"nagging)\b",
        normalized,
    ):
        set_complaints_enabled(enabling)
        responder(
            finalizar_resposta(
                "Reclamações ativadas." if enabling
                else "Reclamações desativadas nesta sessão."
            ),
            personalizar=False,
        )
        return True

    return False


def _processar_comando(comando):
    global modo_voz, pending_critical_action, pending_whatsapp_action

    contexto = _history_context()
    normalized_input = _normalize_feature_command(comando)
    if normalized_input == "login" or normalized_input.startswith("login ") or normalized_input == "cadastro" or normalized_input.startswith("cadastro "):
        _append_history("Usuário", normalized_input.split(" ", 1)[0])
    else:
        _append_history("Usuário", comando)

    if _handle_pending_critical_action(comando):
        return
    if _handle_pending_whatsapp_action(comando):
        return
    if _handle_session_feature_command(comando):
        return

    normalized_sync = _normalize_feature_command(comando)
    if normalized_sync in {"ajuda", "help", "comandos"}:
        responder(
            "Comandos disponíveis: cadastro, login, logout, status supabase, sync, ajuda; "
            "recursos, proteção, proteção ativar, proteção desativar, proteção limites.",
            personalizar=False,
        )
        return

    if normalized_sync in {"status supabase", "estado supabase"}:
        try:
            from .sync_service import detailed_status
            status = detailed_status()
            if not status["configured"]:
                responder(
                    "Supabase indisponível: configuração não definida.",
                    personalizar=False,
                )
                return
            responder(
                f"Conexão: {status['connection']}; autenticação: "
                f"{'conectada' if status['authenticated'] else 'desconectada'}; "
                f"conta: {status['email'] or 'indisponível'}; "
                f"dispositivo: {status['device_id']}; "
                f"pendentes: {status['pending']}; "
                f"última sincronização: {status['last_success'] or 'indisponível'}; "
                f"último erro: {status['last_error'] or 'nenhum'}.",
                personalizar=False,
            )
        except Exception as error:
            responder(f"Não foi possível consultar o Supabase: {error}", personalizar=False)
        return

    if normalized_sync in {"recursos", "uso de recursos"}:
        try:
            status = _resource_monitor.status() if '_resource_monitor' in globals() else None
            if not status:
                responder("Monitoramento de recursos indisponível.", personalizar=False)
            elif not status["available"]:
                responder(status["error"] or "Monitoramento de recursos indisponível.", personalizar=False)
            else:
                last = status["last"]
                responder(
                    "Sistema: "
                    f"CPU {last.get('cpu_global', 'indisponível')}%, "
                    f"RAM {last.get('ram_global', 'indisponível')}%; "
                    f"Betty: CPU {last.get('cpu_betty', 'indisponível')}%, "
                    f"RAM {last.get('ram_betty_percent', 'indisponível')}%.",
                    personalizar=False,
                )
        except Exception as error:
            responder(f"Não foi possível consultar os recursos: {error}", personalizar=False)
        return

    if normalized_sync in {"proteção", "protecao", "proteção limites", "protecao limites"}:
        try:
            status = _resource_monitor.status() if '_resource_monitor' in globals() else None
            if not status:
                responder("Monitoramento de recursos indisponível.", personalizar=False)
            elif not status["available"]:
                responder(status["error"] or "Monitoramento de recursos indisponível.", personalizar=False)
            else:
                limits = status["limits"]
                responder(
                    f"Proteção {'ativada' if status['enabled'] else 'desativada'}; "
                    f"CPU global {limits['cpu_global']}%; RAM global {limits['ram_global']}%; "
                    f"RAM da Betty {limits['ram_betty']}%; CPU da Betty {limits['cpu_betty']}%; "
                    f"duração crítica {status['critical_seconds']} s.",
                    personalizar=False,
                )
        except Exception as error:
            responder(f"Não foi possível consultar a proteção: {error}", personalizar=False)
        return

    if normalized_sync in {"proteção ativar", "protecao ativar"}:
        if '_resource_monitor' in globals():
            _resource_monitor.set_enabled(True)
            responder("Proteção automática ativada.", personalizar=False)
        else:
            responder("Monitoramento de recursos indisponível.", personalizar=False)
        return

    if normalized_sync in {"proteção desativar", "protecao desativar"}:
        if '_resource_monitor' in globals():
            _resource_monitor.set_enabled(False)
            responder("Proteção automática desativada; monitoramento continuará ativo.", personalizar=False)
        else:
            responder("Monitoramento de recursos indisponível.", personalizar=False)
        return

    if normalized_sync in {
        "status sync",
        "estado sync",
        "estado da sincronizacao",
        "estado da sincronização",
    }:
        try:
            from .sync_service import get_sync
            client, engine = get_sync()
            status = engine.status()
            account = "conectada" if client and client.is_connected() else "desconectada"
            responder(
                f"Conta {account}; dispositivo {status['device_id']}; "
                f"{status['pending']} operação(ões) pendente(s).",
                personalizar=False,
            )
        except Exception as error:
            responder(f"Não consegui consultar a sincronização: {error}", personalizar=False)
        return

    if normalized_sync in {
        "sync",
        "sincronizar",
        "sincronizar agora",
        "sincronizacao agora",
        "sincronização agora",
    }:
        try:
            from .sync_service import get_sync
            client, engine = get_sync()
            if not client or not client.is_connected():
                responder("Faça login na conta antes de sincronizar.", personalizar=False)
                return
            from .sync_service import synchronization_collections
            result = engine.synchronize(synchronization_collections())
            responder(
                f"Sincronização concluída: {result['sent']} enviadas "
                f"e {result['received']} recebidas.",
                personalizar=False,
            )
        except Exception as error:
            responder(f"A sincronização continua disponível offline: {error}", personalizar=False)
        return

    if normalized_sync in {"logout", "sair da conta", "desconectar conta"}:
        try:
            from .sync_service import get_sync
            client, _ = get_sync()
            if client:
                client.disconnect()
            from .sync_service import set_authenticated_client
            set_authenticated_client(client) if client else None
            responder("Conta desconectada.", personalizar=False)
        except Exception as error:
            responder(f"Não consegui desconectar a conta: {error}", personalizar=False)
        return

    if normalized_sync == "login" or normalized_sync.startswith("login ") or normalized_sync == "cadastro" or normalized_sync.startswith("cadastro "):
        parts = comando.strip().split(maxsplit=2)
        email = parts[1].strip() if len(parts) >= 2 else ""
        if not email:
            email = input("E-mail: ").strip()
        if not email:
            responder("É necessário informar um e-mail.", personalizar=False)
            return
        password = getpass.getpass("Senha: ")
        if not password:
            responder("É necessário informar uma senha.", personalizar=False)
            return
        try:
            from .supabase import SupabaseClient
            client = SupabaseClient()
            if normalized_sync.startswith("cadastro"):
                client.sign_up(email, password)
                responder("Cadastro solicitado; confirme o e-mail se necessário.", personalizar=False)
            else:
                client.sign_in(email, password)
                from .sync_service import set_authenticated_client
                set_authenticated_client(client)
                responder("Login concluído.", personalizar=False)
        except Exception as error:
            responder(f"Falha de conta: {error}", personalizar=False)
        return

    if comando.lower().strip() == "voz":
        modo_voz = True
        responder("Modo voz ativado.")
        return

    if comando.lower().strip() == "teclado":
        responder(
            "A entrada por texto está sempre disponível; "
            "a escuta por voz continua ativa."
        )
        return

    # Comando de parada no modo voz
    if modo_voz and comando.lower().strip() in ["pare", "sair", "desativar"]:
        modo_voz = False
        responder("Modo voz desativado.")
        return

    comando_normalizado = comando.casefold().strip(" \t.,!?;:")
    if comando_normalizado in {"hora", "horas", "horário", "horario"}:
        acao = "TIME"
    elif _is_pause_media_command(comando):
        acao = "PAUSE_MEDIA"
    else:
        reminder = parse_simple_reminder(comando)
        if reminder:
            acao = (
                f"CREATE_REMINDER|{reminder['due_at']}|"
                f"{reminder['recurrence']}|{reminder['title']}"
            )
        else:
            try:
                acao = classify(comando, contexto)
            except RuntimeError as error:
                print(f"[Betty] Falha no roteador local: {error}")
                responder(
                    finalizar_resposta(
                        "Não consegui acessar o modelo local. Verifique se o Ollama está em execução e se o modelo qwen2.5:3b está instalado."
                    ),
                    personalizar=False,
                )
                return

    #print(f"[Betty] IA: {acao!r}")

    if acao == "TIME":
        resultado = f"São {get_time()}."
        responder(resultado)

    elif acao == "BATTERY":
        if not battery_available:
            responder("Este dispositivo não possui uma bateria disponível.")
            return

        battery = get_battery()
        if battery is None:
            responder("Não foi possível obter o nível da bateria.")
            return

        resultado = f"Bateria em {battery} por cento."
        responder(resultado)

    elif acao == "CPU":
        resultado = cpu_info()
        responder(resultado)

    elif acao == "UPTIME":
        resultado = uptime_info()
        responder(resultado)

    elif acao == "VOLUME_NOW":
        resultado = volume_now()
        responder(resultado)

    elif acao == "POWEROFF":
        pending_critical_action = (
            "POWEROFF",
            time.monotonic() + CRITICAL_CONFIRMATION_SECONDS,
        )
        responder(
            finalizar_resposta(
                "Confirme o desligamento respondendo confirmar desligamento."
            ),
            personalizar=False,
        )

    elif acao == "REBOOT":
        pending_critical_action = (
            "REBOOT",
            time.monotonic() + CRITICAL_CONFIRMATION_SECONDS,
        )
        responder(
            finalizar_resposta(
                "Confirme a reinicialização respondendo confirmar reinicialização."
            ),
            personalizar=False,
        )

    elif acao.startswith("VOLUME_UP"):
        partes = acao.split()

        if len(partes) > 1:
            quantidade = int(partes[1].replace("%", ""))
            resultado = volume_up(quantidade)
        else:
            resultado = volume_up()

        responder(resultado)

    elif acao == "TEMPERATURE":
        temperatura = int(round(get_temperature()))
        responder(
            finalizar_resposta(f"{temperatura}°C"),
            personalizar=False,
            fala=finalizar_resposta(f"{temperatura} graus Celsius"),
        )

    elif acao.startswith("CREATE_REMINDER|"):
        partes = acao.split("|", 3)
        if len(partes) != 4:
            responder("Diga a data, o horário e o que devo lembrar.")
            return

        _, data_hora, recorrencia, descricao = partes
        try:
            lembrete = create_reminder(data_hora, recorrencia, descricao)
        except (OSError, RuntimeError, ValueError) as error:
            responder(f"Não consegui criar esse lembrete: {error}")
            return

        data = time.strftime(
            "%d/%m/%Y",
            time.strptime(lembrete["due_at"], "%Y-%m-%dT%H:%M"),
        )
        horario = lembrete["due_at"][11:16]
        responder(
            f"Lembrete {lembrete['id']} anotado: {lembrete['title']}, "
            f"em {data} às {horario}."
        )

    elif acao == "REMINDER_DETAILS":
        responder("Diga também a data, o horário e o que devo lembrar.")

    elif acao == "TODAY_AGENDA":
        try:
            lembretes = list_today_reminders()
        except (OSError, RuntimeError, ValueError) as error:
            responder(f"Não consegui consultar a agenda: {error}")
            return

        if not lembretes:
            responder("Sua agenda de hoje está vazia. Aproveite enquanto pode.")
            return

        itens = [
            f"{lembrete['due_at'][11:16]} — {lembrete['title']} "
            f"(lembrete {lembrete['id']})"
            for lembrete in lembretes
        ]
        responder("Para hoje: " + "; ".join(itens) + ".")

    elif acao == "PENDING_REMINDERS":
        try:
            lembretes = list_pending_reminders()
        except (OSError, RuntimeError, ValueError) as error:
            responder(f"Não consegui consultar os lembretes: {error}")
            return

        if not lembretes:
            responder("Você não tem lembretes pendentes. Que milagre.")
            return

        itens = [
            f"número {lembrete['id']}: {lembrete['title']}, "
            f"{lembrete['due_at'][:16].replace('T', ' às ')}"
            for lembrete in lembretes
        ]
        responder("Pendentes: " + "; ".join(itens) + ".")

    elif acao.startswith("COMPLETE_REMINDER|"):
        try:
            identificador = int(acao.split("|", 1)[1].strip())
            concluido = complete_reminder(identificador)
        except (IndexError, OSError, RuntimeError, ValueError) as error:
            responder(f"Não consegui concluir esse lembrete: {error}")
            return

        if concluido:
            responder(f"O lembrete {identificador} foi concluído.")
        else:
            responder(f"Não encontrei um lembrete pendente com o número {identificador}.")

    elif acao.startswith("VOLUME_DOWN"):
        partes = acao.split()

        if len(partes) > 1:
            quantidade = int(partes[1].replace("%", ""))
            resultado = volume_down(quantidade)
        else:
            resultado = volume_down()

        responder(resultado)

    elif acao == "MUTE":
        mute()
        resultado = volume_now()

        responder(resultado)

    elif acao == "NEXT_MEDIA":
        resultado = proxima_media()
        responder(resultado)
    elif acao == "PREVIOUS_MEDIA":
        anterior_media()
    elif acao == "PAUSE_MEDIA":
        if pausar_temporario(wait=True):
            print("[Betty] Música pausada.")
        else:
            print("[Betty] Não consegui pausar a música.")

    elif acao in {"MUSIC_PLAY", "MUSIC_RESUME"}:
        result = media_resume()
        if result["status"] == "playing":
            responder("A reprodução foi retomada.")
        else:
            responder("Não consegui retomar a reprodução do player disponível.")

    elif acao.startswith("MUSIC_PLAY|"):
        query = acao.partition("|")[2].strip()
        result = media_play(query)
        if result["status"] == "search_opened":
            responder(f"Pesquisei {query} no player de música.")
        else:
            responder("Não encontrei um player compatível para reproduzir essa música.")

    elif acao == "MUSIC_PAUSE":
        result = media_pause()
        responder(
            "Música pausada."
            if result["status"] == "paused"
            else "Não consegui pausar o player disponível."
        )

    elif acao == "MUSIC_NEXT":
        result = media_next()
        responder(
            "Avançando para a próxima música."
            if result["status"] == "changed"
            else "Não consegui avançar a música no player disponível."
        )

    elif acao == "MUSIC_PREVIOUS":
        result = media_previous()
        responder(
            "Voltando para a música anterior."
            if result["status"] == "changed"
            else "Não consegui voltar para a música anterior."
        )

    elif acao == "MUSIC_CURRENT":
        result = media_status()
        if result["status"] == "unavailable":
            responder("Não há um player compatível disponível.")
        elif result.get("track"):
            responder(f"Está tocando: {result['track']}.")
        else:
            responder("Não consegui identificar a música atual.")

    elif acao.startswith("WHATSAPP_FIND_CONTACT|"):
        name = acao.partition("|")[2].strip()
        matches = resolve_contact(name)
        if not matches:
            responder(
                f"Não encontrei um contato chamado {name}. "
                "Informe o nome e o telefone para cadastrar."
            )
        elif len(matches) > 1:
            responder(
                "Encontrei contatos semelhantes: "
                + ", ".join(match["name"] for match in matches)
                + ". Diga o nome completo."
            )
        else:
            responder(f"Contato encontrado: {matches[0]['name']}.")

    elif acao.startswith("WHATSAPP_ADD_CONTACT|"):
        _, name, phone = acao.split("|", 2)
        try:
            contact = add_contact(name, phone)
        except WhatsAppError as error:
            responder(f"Não consegui cadastrar o contato: {error}")
        else:
            responder(f"Contato {contact['name']} cadastrado.")

    elif acao.startswith("WHATSAPP_PREPARE|"):
        parts = acao.split("|", 2)
        if len(parts) != 3:
            responder("Informe o contato e a mensagem.")
        else:
            try:
                prepared = prepare_whatsapp_message(parts[1], parts[2])
            except WhatsAppError as error:
                responder(str(error))
            else:
                if prepared["status"] == "ambiguous":
                    responder(
                        "Há mais de um contato possível: "
                        + ", ".join(prepared["contacts"])
                        + ". Diga o nome completo."
                    )
                else:
                    pending_whatsapp_action = (
                        prepared,
                        time.monotonic() + WHATSAPP_CONFIRMATION_SECONDS,
                    )
                    responder(
                        f"Vou preparar para {prepared['contact']}: "
                        f"'{prepared['message']}'. Posso abrir o WhatsApp?",
                        personalizar=False,
                    )

    elif acao == "WHATSAPP_STATUS":
        status = whatsapp_status()
        responder(
            f"O WhatsApp Web usa busca nativa em Chrome/Edge; "
            f"{status['optional_contacts']} contato(s) opcional(is) cadastrado(s)."
        )

    elif acao == "WHATSAPP_DISCONNECT":
        responder(
            "Não guardo sessão nem senha do WhatsApp. "
            "Saia da conta diretamente no WhatsApp Web quando desejar."
        )

    elif acao.startswith("OPEN_PROGRAM"):
        partes = acao.split(maxsplit=1)

        if len(partes) > 1:
            programa = partes[1]
            resultado = open_program(programa)

            responder(resultado)

    elif acao.startswith("OPEN_GAME"):
        jogo = acao.split(" ", 1)[1]
        resultado = open_steam_game(jogo)

        responder(resultado)

    elif acao.startswith("SEARCH_WEB"):
        partes = acao.split("|", 1)

        if len(partes) > 1:
            query = partes[1].strip()
        else:
            query = comando

        print(f"[Betty] Pesquisando: {query}")

        resultados = search_web(query)

        if not resultados:
            resultado = "Não encontrei resultados."
            responder(resultado)
            return

        try:
            resumo = summarize_search(query, resultados)
        except RuntimeError as error:
            print(f"[Betty] Falha ao resumir a pesquisa: {error}")
            responder(
                finalizar_resposta(
                    "Não consegui resumir os resultados com o modelo local."
                ),
                personalizar=False,
            )
            return

        print(f"[Betty] {resumo}")
        _append_history("Betty", resumo)
        speak(resumo)
    elif acao.startswith("SAVE_MEMORY|"):
        comando_lower = comando.lower().strip()

        palavras_pergunta = (
            "qual ",
            "quem ",
            "onde ",
            "quando ",
            "como ",
            "por que ",
            "porque ",
            "o que ",
            "você lembra",
            "voce lembra",
        )

        eh_pergunta = comando_lower.endswith("?") or comando_lower.startswith(
            palavras_pergunta
        )

        if eh_pergunta:
            print(
                f"[Betty] "
                f"{personalizar_resposta('Isso parece ser uma pergunta. Memória não alterada.')}"
            )
            return

        partes = acao.split("|", 2)

        if len(partes) == 3:
            chave = partes[1].strip()
            valor = partes[2].strip()

            save_memory(chave, valor)

            responder("A Betty vai se lembrar disso.")
    elif acao.startswith("GET_MEMORY|"):
        partes = acao.split("|", 1)

        if len(partes) == 2:
            chave = partes[1].strip()
            valor = get_memory(chave)

            if valor is None:
                resultado = "Não tenho essa informação na memória. Eu diria"
            else:
                resultado = f"Na minha memória, é: {valor}. Eu diria"

            responder(resultado)
    elif acao.startswith("CALCULATE|"):
        expressao = acao.split("|", 1)[1].strip()

        try:
            resultado = calcular(expressao)
        except Exception:
            responder("Não consegui calcular isso.")
        else:
            responder(f"O resultado é: {resultado}.")
    elif acao == "READ_SCREEN":
        resultado = analyze_screen()
        if not resultado:
            responder("Não consegui identificar o que aparece na tela.")
            return

        try:
            comentario = comentar_tela(resultado)
        except RuntimeError as error:
            print(f"[Betty] Falha ao comentar a tela: {error}")
            responder(
                finalizar_resposta(
                    "Não consegui comentar a tela usando o modelo local."
                ),
                personalizar=False,
            )
            return
        responder(comentario, personalizar=False)

    elif acao == "UNKNOWN":
        try:
            resposta = conversar(comando, contexto)
        except RuntimeError as error:
            print(f"[Betty] Falha na conversa local: {error}")
            responder(
                finalizar_resposta(
                    "Não consegui responder agora porque o modelo local não está disponível."
                ),
                personalizar=False,
            )
            return

        print(f"[Betty] {resposta}")
        _append_history("Betty", resposta)
        speak(resposta)


def processar_comando(comando):
    global _active_user_thread_id
    task_in_progress.set()
    previous_user_thread_id = _active_user_thread_id
    _active_user_thread_id = threading.get_ident()

    try:
        mensagem_retorno = register_interaction()
        if mensagem_retorno:
            print(f"[Betty] {mensagem_retorno}")
            speak(mensagem_retorno)

        _processar_comando(comando)
    finally:
        _active_user_thread_id = previous_user_thread_id
        task_in_progress.clear()


def _listen_for_voice_command():
    global modo_voz

    try:
        comando = listen_for_command(
            stop_event=stop_voice_listener,
            should_pause=lambda: (
                is_speaking.is_set()
                or audio_queue.unfinished_tasks > 0
                or task_in_progress.is_set()
                or screen_task_in_progress.is_set()
            ),
        )
    except (WakeWordConfigurationError, MicrophoneError) as error:
        print(f"[Betty] Modo de voz desativado: {error}")
        modo_voz = False
    else:
        if comando and modo_voz and not stop_voice_listener.is_set():
            voice_commands.put(comando)
    finally:
        voice_listener_active.clear()


def _read_text_commands():
    while not shutdown_requested.is_set():
        try:
            comando = input(">>> ")
        except EOFError:
            print("[Betty] Entrada de texto encerrada.")
            return

        if comando.strip():
            text_commands.put(comando.strip())


def main():
    global voice_listener_thread

    try:
        comando = voice_commands.get_nowait()
    except queue.Empty:
        try:
            comando = text_commands.get_nowait()
        except queue.Empty:
            comando = None

    if comando:
        normalized = _normalize_feature_command(comando)
        if normalized.startswith("login ") or normalized.startswith("cadastro "):
            print(f"[Usuário]: {normalized.split(' ', 1)[0]}")
        else:
            print(f"[Usuário]: {comando}")
        processar_comando(comando)
        return

    if modo_voz and not (
        is_speaking.is_set()
        or audio_queue.unfinished_tasks > 0
        or voice_listener_active.is_set()
    ):
        voice_listener_active.set()
        voice_listener_thread = threading.Thread(
            target=_listen_for_voice_command,
            daemon=True,
        )
        voice_listener_thread.start()


def _announce_reminders(lembretes):
    task_in_progress.set()
    try:
        itens = ", ".join(
            f"{lembrete['title']}, agendado para "
            f"{lembrete['due_at'].replace('T', ' às ')}"
            for lembrete in lembretes
        )
        mensagem = (
            f"Mestre, está na hora de {itens}. Não me faça repetir, "
            "criatura problemática, eu diria."
        )
        responder(finalizar_resposta(mensagem), personalizar=False)
    finally:
        task_in_progress.clear()


def run():
    global battery_available, _resource_monitor

    if is_android():
        from .android import run_android
        run_android()
        return

    try:
        initialize_application_index()
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print(f"[Betty] Não foi possível carregar o índice de aplicativos: {error}")

    battery_available = has_battery()

    try:
        from .sync_service import get_sync
        sync_client, _ = get_sync()
        if sync_client and sync_client.recover_session():
            print("[Betty] Sessão Supabase recuperada.")
    except Exception as error:
        print(f"[Betty] Supabase indisponível em modo local: {error}")

    def resource_shutdown(reason: str) -> None:
        print(f"[Betty] Encerramento seguro solicitado: {reason}")
        shutdown_requested.set()
        stop_voice_listener.set()
        if _resource_monitor:
            _resource_monitor.stop()
        try:
            from .sync_service import stop_auto_sync
            stop_auto_sync()
        except Exception as error:
            print(f"[Betty] Não foi possível parar a sincronização automática: {error}")

    try:
        from .resource_monitor import ResourceMonitor
        _resource_monitor = ResourceMonitor(
            announce=lambda message: speak(message),
            shutdown=resource_shutdown,
        )
        _resource_monitor.start()
        if not _resource_monitor.available:
            print(f"[Betty] {_resource_monitor.error}")
    except Exception as error:
        print(f"[Betty] Não foi possível iniciar a proteção de recursos: {error}")

    if battery_available:
        print("[Betty] Bateria detectada; monitoramento ativado.")
    else:
        print("[Betty] Bateria não detectada; funções de bateria desativadas.")

    facial_check_thread = threading.Thread(
        target=facial_check,
        daemon=True,
    )
    facial_check_thread.start()

    monitor_thread = threading.Thread(
        target=monitor,
        kwargs={"check_battery": battery_available},
        daemon=True,
    )
    monitor_thread.start()

    screen_monitor_thread = threading.Thread(target=monitor_screen, daemon=True)
    screen_monitor_thread.start()
    mouse_activity_thread = threading.Thread(
        target=monitor_mouse_activity,
        daemon=True,
    )
    mouse_activity_thread.start()
    if sys.platform.startswith("linux"):
        spelling_thread = threading.Thread(
            target=monitor_spelling,
            daemon=True,
        )
        spelling_thread.start()
    attention_thread = threading.Thread(
        target=monitor_attention,
        args=(
            lambda: (
                task_in_progress.is_set()
                or screen_task_in_progress.is_set()
                or is_speaking.is_set()
                or audio_queue.unfinished_tasks > 0
            ),
            mouse_active_within,
            lambda: session_attention_enabled,
        ),
        daemon=True,
    )
    attention_thread.start()
    reminder_thread = threading.Thread(
        target=monitor_reminders,
        args=(
            lambda: (
                task_in_progress.is_set()
                or screen_task_in_progress.is_set()
                or is_speaking.is_set()
                or audio_queue.unfinished_tasks > 0
            ),
            lambda lembretes: _announce_reminders(lembretes),
        ),
        daemon=True,
    )
    reminder_thread.start()

    text_input_thread = threading.Thread(
        target=_read_text_commands,
        daemon=True,
    )
    text_input_thread.start()

    try:
        while True:
            if shutdown_requested.is_set():
                break
            main()
            time.sleep(0.1) # Cpu friendly

    except KeyboardInterrupt:
        shutdown_requested.set()
    finally:
        shutdown_requested.set()
        stop_voice_listener.set()
        if voice_listener_thread is not None:
            voice_listener_thread.join(timeout=1)
        text_input_thread.join(timeout=0.2)
        if _resource_monitor:
            _resource_monitor.stop()
            if _resource_monitor.thread is not None:
                _resource_monitor.thread.join(timeout=1)
        stop_application_index()
        try:
            from .sync_service import shutdown_sync
            sync_closed = shutdown_sync()
        except Exception as error:
            sync_closed = False
            print(f"[Betty] Não foi possível fechar a sincronização: {error}")
        if _resource_monitor:
            _resource_monitor.record_shutdown_result(sync_closed)
        print("\n[Betty] encerrada com segurança. Eu diria")
        

if __name__ == "__main__":
    run()
