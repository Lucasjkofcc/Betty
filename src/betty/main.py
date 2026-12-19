"""Laço principal e estado da sessão da Betty.

Este módulo é a fachada: guarda o estado da sessão (confirmações pendentes,
histórico, chaves de sessão) e reexporta as funções das skills. O tratamento
dos comandos fica em ``betty.commands`` e os serviços de fundo em
``betty.servicos``; ambos leem estado e skills daqui na hora da chamada.
Por isso muitos imports abaixo parecem "sem uso" para linters: são a API que
esses módulos (e os testes) usam.
"""

import os
import time
import threading
import sys
import queue
import re
import signal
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
        listen_followup,
        stop_speaking,
        get_time,
        cpu_info,
        uptime_info,
        volume_now,
        volume_up,
        volume_down,
        mute,
        open_program,
        close_program,
        open_personal_site,
        open_steam_game,
        search_web,
        poweroff,
        reboot,
        calcular,
        ocr,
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
        register_interaction,
        initialize_application_index,
        stop_application_index,
        WhatsAppError,
        add_contact,
        remove_contact,
        prepare_whatsapp_message,
        open_whatsapp_url,
        send_whatsapp_prepared,
        whatsapp_status,
        search_whatsapp_contacts,
        media_status,
        media_play,
        media_pause,
        media_resume,
        media_next,
        media_previous,
        open_browser,
        close_browser,
        go_back,
        go_forward,
        refresh_page,
        get_current_url,
        get_page_title,
        new_tab,
        switch_tab,
        close_tab,
        click_element,
        click_text,
        click_result,
        double_click_element,
        hover_element,
        scroll_page,
        type_text,
        clear_and_type,
        press_key,
        submit_form,
        select_option,
        read_page,
        read_element,
        get_links,
        get_search_results,
        search_browser,
        get_page_structure,
    )

# Importamos o is_speaking para sincronização apenas no desktop.
if not is_android():
    from .skills.tts_state import is_speaking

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
from .app_logging import log_event
from . import features
from .reminder_parser import parse_simple_reminder
from .skills.autonomy import (
    AutonomyManager,
    add_interest,
    activity_history,
    describe_projects,
    get_interests,
    lucas_research_history,
    knowledge_learned_today,
    recent_discoveries,
    remove_interest,
    rename_interest,
    update_interest_progress,
    observe_interest_message,
)

if __name__ == "__main__":
    # ``python -m betty.main``: os módulos de comandos importam ``betty.main``;
    # sem este alias haveria duas cópias do estado da sessão.
    sys.modules.setdefault("betty.main", sys.modules[__name__])

from . import commands, servicos
from .commands import confirmacoes, conta, sessao
from .commands import whatsapp as whatsapp_commands
from .commands.autonomia import action_matches_request, has_side_effect

history = []
_active_user_thread_id = None

# --- Estado da sessão (lido e alterado pelos módulos de commands/ e servicos) --
modo_voz = True
task_in_progress = threading.Event()
screen_task_in_progress = threading.Event()
voice_listener_active = threading.Event()
stop_voice_listener = threading.Event()
voice_listener_thread = None
voice_commands = queue.Queue()
text_commands = queue.Queue()
# Acorda o laço principal assim que chega um comando (em vez de checar 10x/s).
_command_ready = threading.Event()
MAIN_IDLE_WAIT = 0.5
shutdown_requested = threading.Event()
battery_available = False
pending_critical_action = None
CRITICAL_CONFIRMATION_SECONDS = 60
pending_whatsapp_action = None
WHATSAPP_CONFIRMATION_SECONDS = 60
pending_browser_action = None
pending_browser_click = None    # clique sensível (comprar/excluir...) aguardando confirmação
BROWSER_CONFIRMATION_SECONDS = 60
pending_files_action = None     # organizar downloads: (plano, expira)
pending_task_plan = None        # plano de tarefa aguardando "confirmar tarefa"
pending_learning_reset = None   # apagar aprendizado aguardando confirmação
pending_plugin_action = None    # plugin com permissão "confirm" aguardando confirmação
pending_package_action = None   # atualizar sistema / instalar pacotes: (plano, expira)
session_attention_enabled = True
session_screen_complaints_enabled = True
# Modo silencioso: respostas por texto/notificação, sem falar nem pausar a mídia.
silent_mode = False
# Conversa contínua: depois de responder a um comando de voz, escuta uma
# continuação sem "Betty" por alguns segundos (0 desliga).
try:
    conversation_window = max(0.0, float(os.environ.get("BETTY_CONVERSATION_WINDOW", "6")))
except ValueError:
    conversation_window = 6.0
_followup_pending = False
_resource_monitor = None
_autonomy_manager = None
_autonomy_announcement_lock = threading.Lock()
_shutdown_full_sync = True
_shutdown_in_progress = threading.Event()

_output = threading.local()
_command_lock = threading.RLock()


def _self():
    return sys.modules[__name__]


# --- Serviços (implementados em servicos.py) ---------------------------------
_autonomy_busy = servicos.betty_busy
_autonomy_announce = servicos.autonomy_announce
_get_autonomy_manager = servicos.get_autonomy_manager
_notify_discord = servicos.notify_discord
_screen_monitor_skip_reason = servicos.screen_monitor_skip_reason
_comentar_tela_periodicamente = servicos.comment_screen_once
_monitor_ollama_health = servicos.monitor_ollama_health
_announce_reminders = servicos.announce_reminders
monitor = servicos.monitor_battery
monitor_screen = servicos.monitor_screen
SCREEN_PRESENCE_WINDOW = servicos.SCREEN_PRESENCE_WINDOW
OLLAMA_HEALTH_INTERVAL = servicos.OLLAMA_HEALTH_INTERVAL

# --- Comandos (implementados em commands/) -----------------------------------
_normalize_feature_command = commands.normalize
_is_pause_media_command = sessao.is_pause_media_command
_autonomy_action_matches_request = action_matches_request


def _handle_pending_critical_action(comando):
    return confirmacoes.handle_critical(_self(), comando)


def _handle_pending_whatsapp_action(comando):
    return confirmacoes.handle_whatsapp(_self(), comando)


def _handle_pending_browser_action(comando):
    return confirmacoes.handle_browser(_self(), comando)


def _handle_typing_monitor_command(normalized):
    return sessao.handle_typing_monitor(_self(), normalized)


def _handle_feature_manager_command(normalized):
    return sessao.handle_feature_manager(_self(), normalized)


def _handle_session_feature_command(comando):
    return sessao.handle_session_feature(_self(), comando)


def _handle_natural_whatsapp_command(comando):
    return whatsapp_commands.handle_natural_command(_self(), comando)


# --- Histórico e saída -------------------------------------------------------

def _append_history(role, texto):
    normalized = re.sub(r"\s+", " ", texto).strip()
    if normalized:
        history.append(f"{role}: {normalized}")
        del history[:-20]


def _history_context():
    return "\n".join(history[-20:])


def _emit(texto):
    """Fala a resposta, ou entrega ao destino remoto (ex.: Discord) se houver."""
    sink = getattr(_output, "sink", None)
    if sink is not None:
        sink(texto)
    else:
        speak(texto)


def responder(texto, *, personalizar=True, fala=None):
    if texto is None:
        return
    resposta = personalizar_resposta(texto) if personalizar else texto
    if _active_user_thread_id == threading.get_ident():
        _append_history("Betty", resposta)
    print(f"[Betty] {resposta}")

    sink = getattr(_output, "sink", None)
    if sink is not None:
        sink(resposta)
        return
    if silent_mode:
        from .sistema_operacional import notify
        notify("Betty", resposta)
        return

    pausar_temporario()
    try:
        speak(fala if fala is not None else resposta)
    finally:
        retomar_temporario()


# --- Roteamento de comandos --------------------------------------------------

_QUICK_TIME = {"hora", "horas", "horário", "horario"}


def _route(comando, contexto):
    """Ação para o comando: atalhos locais primeiro, o modelo só se precisar."""
    if comando.casefold().strip(" \t.,!?;:") in _QUICK_TIME:
        return "TIME"
    if _is_pause_media_command(comando):
        return "PAUSE_MEDIA"
    reminder = parse_simple_reminder(comando)
    if reminder:
        return f"CREATE_REMINDER|{reminder['due_at']}|{reminder['recurrence']}|{reminder['title']}"
    return classify(comando, contexto)


def _processar_comando(comando):
    global modo_voz
    if _shutdown_in_progress.is_set():
        return

    contexto = _history_context()
    normalized = _normalize_feature_command(comando)
    try:
        from .humor import get_mood
        get_mood().observe_user(normalized)
    except Exception:
        pass
    # Nunca guardar o e-mail digitado depois de "login"/"cadastro" no histórico.
    _append_history(
        "Usuário",
        normalized.split(" ", 1)[0] if conta.is_login_command(normalized) else comando,
    )

    if (
        _handle_pending_critical_action(comando)
        or _handle_pending_whatsapp_action(comando)
        or _handle_pending_browser_action(comando)
        or confirmacoes.handle_browser_click(_self(), comando)
        or _handle_session_feature_command(comando)
        or _handle_natural_whatsapp_command(comando)
        or commands.handle_text(_self(), comando, normalized)
    ):
        return

    simples = comando.lower().strip()
    if simples == "voz":
        modo_voz = True
        responder("Modo voz ativado.")
        return
    if simples == "teclado":
        responder("A entrada por texto está sempre disponível; a escuta por voz continua ativa.")
        return
    if modo_voz and simples in ("pare", "sair", "desativar"):
        modo_voz = False
        responder("Modo voz desativado.")
        return

    try:
        acao = _route(comando, contexto)
    except RuntimeError as error:
        print(f"[Betty] Falha no roteador local: {error}")
        responder(
            finalizar_resposta(
                "Não consegui acessar o modelo local. Verifique se o Ollama está em "
                "execução e se o modelo qwen2.5:3b está instalado."
            ),
            personalizar=False,
        )
        return

    if has_side_effect(acao) and not _autonomy_action_matches_request(acao, comando):
        responder(
            "Não alterei nem iniciei a autonomia: esse comando não pediu isso claramente.",
            personalizar=False,
        )
        return

    commands.dispatch(_self(), acao, comando, contexto)


def processar_comando(comando):
    global _active_user_thread_id
    with _command_lock:
        if _autonomy_manager is not None:
            _autonomy_manager.interrupt()
        task_in_progress.set()
        previous_user_thread_id = _active_user_thread_id
        _active_user_thread_id = threading.get_ident()

        try:
            mensagem_retorno = register_interaction()
            if mensagem_retorno:
                print(f"[Betty] {mensagem_retorno}")
                _emit(mensagem_retorno)

            try:
                observe_interest_message(comando)
            except (OSError, RuntimeError, ValueError) as error:
                print(f"[Betty Autonomy] Não consegui atualizar o perfil de interesses: {error}")
            started = time.monotonic()
            try:
                _processar_comando(comando)
            except Exception as error:
                # Uma skill quebrada não pode derrubar o loop principal.
                log_event(
                    "command_failed",
                    level=40,
                    error=type(error).__name__,
                    detail=str(error)[:300],
                    duration=round(time.monotonic() - started, 3),
                )
                _learn_outcome(comando, ok=False, error=type(error).__name__)
                print(f"[Betty] Erro ao executar o comando: {type(error).__name__}: {error}")
                responder(
                    "Algo quebrou enquanto eu fazia isso. O erro foi registrado no log, eu diria.",
                    personalizar=False,
                )
            else:
                log_event("command_completed", duration=round(time.monotonic() - started, 3))
                _learn_outcome(comando, ok=True)
        finally:
            _active_user_thread_id = previous_user_thread_id
            task_in_progress.clear()


def _learn_outcome(comando, *, ok, error=None):
    """Registra uso/erro para o aprendizado local (nunca o texto do comando)."""
    from . import aprendizado
    learner = aprendizado.active_learner()
    if learner is not None:
        try:
            learner.record_command(comando, ok=ok, error=error)
        except Exception as exc:
            print(f"[Betty] Aprendizado indisponível: {exc}")


def executar_comando_remoto(comando):
    """Roda um comando como se fosse digitado, mas devolve as respostas em vez de falar.

    Usado pelo Discord: abrir programa, mídia, lembretes, conversa etc. passam
    pelo mesmo caminho do terminal/voz. Retorna a lista de respostas da Betty.
    """
    respostas = []
    with _command_lock:
        _output.sink = respostas.append
        try:
            processar_comando(comando)
        finally:
            _output.sink = None
    return respostas


# --- Entrada de voz e texto --------------------------------------------------

def _voice_should_pause():
    return (
        is_speaking.is_set()
        or audio_queue.unfinished_tasks > 0
        or task_in_progress.is_set()
        or screen_task_in_progress.is_set()
    )


def _listen_for_voice_command():
    global modo_voz
    try:
        comando = listen_for_command(stop_event=stop_voice_listener, should_pause=_voice_should_pause)
    except (WakeWordConfigurationError, MicrophoneError) as error:
        print(f"[Betty] Modo de voz desativado: {error}")
        modo_voz = False
    else:
        if comando and modo_voz and not stop_voice_listener.is_set():
            voice_commands.put(comando)
    finally:
        voice_listener_active.clear()
        _command_ready.set()


def _read_text_commands():
    while not shutdown_requested.is_set():
        try:
            comando = input(">>> ")
        except EOFError:
            print("[Betty] Entrada de texto encerrada.")
            return
        if comando.strip():
            text_commands.put(comando.strip())
            _command_ready.set()


def _listen_for_followup():
    """Continuação da conversa sem palavra de ativação (janela curta)."""
    global modo_voz
    try:
        comando = listen_followup(
            conversation_window, stop_event=stop_voice_listener, should_pause=_voice_should_pause
        )
    except (WakeWordConfigurationError, MicrophoneError) as error:
        print(f"[Betty] Modo de voz desativado: {error}")
        modo_voz = False
    else:
        if comando and modo_voz and not stop_voice_listener.is_set():
            voice_commands.put(comando)
    finally:
        voice_listener_active.clear()
        _command_ready.set()


def _next_command():
    for origem, fila in (("voz", voice_commands), ("texto", text_commands)):
        try:
            return fila.get_nowait(), origem
        except queue.Empty:
            continue
    return None, None


def main():
    global voice_listener_thread, _followup_pending

    comando, origem = _next_command()
    if comando:
        normalized = _normalize_feature_command(comando)
        mostrado = normalized.split(" ", 1)[0] if conta.is_login_command(normalized) else comando
        print(f"[Usuário]: {mostrado}")
        processar_comando(comando)
        _followup_pending = origem == "voz" and conversation_window > 0 and not silent_mode
        return

    if modo_voz and features.should_run("voice") and not (
        is_speaking.is_set()
        or audio_queue.unfinished_tasks > 0
        or voice_listener_active.is_set()
    ):
        target = _listen_for_followup if _followup_pending else _listen_for_voice_command
        _followup_pending = False
        voice_listener_active.set()
        voice_listener_thread = threading.Thread(
            target=target,
            name="betty-voice",
            daemon=True,
        )
        voice_listener_thread.start()


# --- Execução ----------------------------------------------------------------

def run():
    global battery_available, _shutdown_full_sync, _autonomy_manager
    from .cli import dispatch
    exit_code = dispatch(sys.argv[1:])
    if exit_code is not None:
        raise SystemExit(exit_code)
    print("[Betty] iniciada, eu diria")
    _shutdown_full_sync = True
    _shutdown_in_progress.clear()
    from .app_logging import configure_logging
    configure_logging()
    log_event("application_started")

    if is_android():
        from .android import run_android
        run_android()
        return

    keyboard_shutdown = False
    original_sigint_handler = signal.getsignal(signal.SIGINT)

    # A entrada de texto aparece já; os serviços opcionais podem demorar.
    text_input_thread = threading.Thread(
        target=_read_text_commands,
        name="betty-text-input",
        daemon=True,
    )
    text_input_thread.start()

    servicos.prepare_storage()
    battery_available = has_battery()
    servicos.start_resource_monitor()

    _autonomy_manager = _get_autonomy_manager()
    autonomy_status = _autonomy_manager.status()
    if autonomy_status["enabled"] and not autonomy_status["paused"]:
        _autonomy_manager.resume()
        print("[Betty Autonomy] Atividades autônomas retomadas após inicialização.")

    if battery_available:
        print("[Betty] Bateria detectada; monitoramento ativado.")
    else:
        print("[Betty] Bateria não detectada; funções de bateria desativadas.")

    servicos.start_background_services(battery_available)
    perfil = features.get_manager().effective_profile()
    print(f"[Betty] Perfil de recursos: {perfil} (betty skills mostra o estado de cada funcionalidade).")

    try:
        while not shutdown_requested.is_set():
            _command_ready.clear()
            main()
            if voice_commands.empty() and text_commands.empty():
                _command_ready.wait(MAIN_IDLE_WAIT)
    except KeyboardInterrupt:
        keyboard_shutdown = True
        _shutdown_full_sync = False
        shutdown_requested.set()
        # Um Ctrl+C inicia o encerramento; os seguintes não podem abortar a limpeza.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    finally:
        servicos.shutdown_services(
            keyboard_shutdown=keyboard_shutdown,
            text_input_thread=text_input_thread,
        )
        print("\n[Betty] encerrada com segurança. Eu diria")
        if keyboard_shutdown:
            signal.signal(signal.SIGINT, original_sigint_handler)


if __name__ == "__main__":
    run()
