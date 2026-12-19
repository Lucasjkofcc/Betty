import time
import threading
import random
import sys
import queue
import re
import unicodedata
import sqlite3
import getpass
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
BROWSER_CONFIRMATION_SECONDS = 60
session_attention_enabled = True
session_screen_complaints_enabled = True
_resource_monitor = None
_autonomy_manager = None
_autonomy_announcement_lock = threading.Lock()
_shutdown_full_sync = True
_shutdown_in_progress = threading.Event()


def _autonomy_busy():
    return bool(
        task_in_progress.is_set()
        or screen_task_in_progress.is_set()
        or is_speaking.is_set()
        or audio_queue.unfinished_tasks > 0
    ) if not is_android() else task_in_progress.is_set()


def _autonomy_announce(record):
    sources = record.get("sources", [])
    if (
        _autonomy_busy()
        or record.get("interest_owner") != "lucas"
        or record.get("evidence_status") != "source_supported"
        or record.get("confidence", 0) < 0.75
        or len({item.get("url") for item in sources if isinstance(item, dict)}) < 2
    ):
        return
    explanation = str(record.get("explanation", "")).strip()
    if not explanation:
        return
    with _autonomy_announcement_lock:
        previous = get_memory("autonomy:last_discovery_announcement")
        try:
            if time.time() - float(previous) < 6 * 60 * 60:
                return
        except (TypeError, ValueError):
            pass
        save_memory("autonomy:last_discovery_announcement", time.time())
    message = (
        f"Lucas, encontrei algo interessante sobre {record.get('subject', 'um assunto')}: "
        f"{explanation[:320]}"
    )
    print(f"[Betty] {message}")
    _notify_discord(f"🔎 {message}")
    if not is_android():
        speak(message)


def _get_autonomy_manager():
    global _autonomy_manager
    if _autonomy_manager is None:
        _autonomy_manager = AutonomyManager(
            resource_status=(
                lambda: _resource_monitor.status()
                if _resource_monitor is not None
                else None
            ),
            is_busy=_autonomy_busy,
            announce=_autonomy_announce,
            should_run=lambda: features.should_run("autonomy"),
        )
        intervalo = features.interval("autonomy")
        if intervalo:
            _autonomy_manager.interval_seconds = max(_autonomy_manager.interval_seconds, intervalo)
    return _autonomy_manager


def _append_history(role, texto):
    normalized = re.sub(r"\s+", " ", texto).strip()
    if normalized:
        history.append(f"{role}: {normalized}")
        del history[:-20]


def _history_context():
    return "\n".join(history[-20:])



_output = threading.local()
_command_lock = threading.RLock()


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

    pausar_temporario()

    try:
        speak(fala if fala is not None else resposta)
    finally:
        retomar_temporario()

def monitor(*, check_battery: bool):
    if not check_battery:
        return  # sem bateria não há o que monitorar: a thread não precisa existir
    while True:
        bateria = battery_check() if features.should_run("battery_monitor") else None

        if bateria:
            print(f"[Betty] {bateria}")
            speak(bateria)

        time.sleep(features.interval("battery_monitor", 40) or 40)


SCREEN_PRESENCE_WINDOW = 10 * 60


def _screen_monitor_skip_reason():
    """Motivo para adiar o comentário periódico da tela (nada é desativado)."""
    if not session_screen_complaints_enabled:
        return "desativado nesta sessão"
    if not features.should_run("screen_monitor"):
        return "pausado/desativado no gerenciador"
    if features.memory_pressure():
        return features.memory_pressure()
    try:
        from .skills.mouse_activity import activity_backend
        if activity_backend() and not mouse_active_within(SCREEN_PRESENCE_WINDOW):
            return "usuário ausente"
    except Exception:
        pass
    if task_in_progress.is_set() or is_speaking.is_set():
        return "Betty ocupada"
    return None


def monitor_screen():
    while True:
        media = features.interval("screen_monitor", 20 * 60) or 20 * 60
        time.sleep(random.uniform(media * 0.5, media * 1.5))
        motivo = _screen_monitor_skip_reason()
        if motivo:
            continue

        with features.heavy_task("screen-monitor") as livre:
            if not livre:
                continue  # outra tarefa pesada (Qwen/visão/navegador) em andamento
            _comentar_tela_periodicamente()


def _comentar_tela_periodicamente():
    screen_task_in_progress.set()
    try:
        descricao = analyze_screen()
        if not descricao:
            print("[Betty] A análise da tela não retornou uma descrição.")
            return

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


def _handle_pending_browser_action(comando):
    global pending_browser_action
    if pending_browser_action is None:
        return False

    if len(pending_browser_action) == 3:
        selector, expires_at, expected_context = pending_browser_action
    else:
        selector, expires_at = pending_browser_action
        expected_context = None
    if expected_context is not None:
        try:
            current_context = f"{get_current_url()} | {get_page_title()}"
        except Exception:
            current_context = ""
        if current_context != expected_context:
            pending_browser_action = None
            responder(
                finalizar_resposta(
                    "A página mudou antes da confirmação; a ação não foi executada."
                ),
                personalizar=False,
            )
            return True
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = unicodedata.normalize("NFD", normalized).encode("ascii", "ignore").decode("ascii")
    normalized = normalized.strip(" \t.,!?;:")

    if time.monotonic() > expires_at:
        pending_browser_action = None
        responder(
            finalizar_resposta("A confirmação expirou; o formulário não foi enviado."),
            personalizar=False,
        )
        return True

    if normalized in {"sim", "confirmar", "confirmar envio", "prosseguir", "enviar"}:
        pending_browser_action = None
        responder(
            "Formulário enviado."
            if submit_form(selector)
            else "Não encontrei o formulário."
        )
        return True

    if normalized in {"nao", "cancelar", "cancela", "nunca", "deixa"}:
        pending_browser_action = None
        responder(finalizar_resposta("Envio cancelado."), personalizar=False)
        return True

    pending_browser_action = None
    return False


def _normalize_feature_command(comando):
    normalized = unicodedata.normalize("NFD", comando.casefold().strip())
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", normalized).strip(" \t.,!?;:")


_TYPING_TARGET = re.compile(
    r"\b(?:olhar|olhando|olha|digitacao|digitando|digito|corretor|teclado)\b"
)
_TYPING_PAUSE = re.compile(
    r"\b(?:para|pare|parar|desativ\w*|desliga\w*|nao)\b.{0,25}"
    r"\b(?:olhar|olhando|olha|digitacao|digitando|digito|corretor|teclado)\b"
)
_TYPING_RESUME = re.compile(
    r"\b(?:pode|volta\w*|ativ\w*|reativ\w*|liga\w*|retoma\w*)\b.{0,25}"
    r"\b(?:olhar|olhando|olha|digitacao|digitando|digito|corretor|teclado)\b"
)


def _handle_typing_monitor_command(normalized):
    if not _TYPING_TARGET.search(normalized) or re.search(r"\b(?:tela|janela|screen)\b", normalized):
        return False
    pausing = bool(_TYPING_PAUSE.search(normalized))
    resuming = bool(_TYPING_RESUME.search(normalized)) and not pausing
    if not pausing and not resuming:
        return False
    from .skills.typing.monitor import get_monitor

    monitor_digitacao = get_monitor()
    if monitor_digitacao is None:
        responder(
            finalizar_resposta(
                "O monitor de digitação não está ligado. Defina BETTY_TYPING_MONITOR=1."
            ),
            personalizar=False,
        )
        return True
    if pausing:
        monitor_digitacao.pause()
        mensagem = "Parei de olhar o que você digita. O que estava em memória foi apagado."
    else:
        monitor_digitacao.resume()
        mensagem = "Voltei a olhar o que você digita."
    responder(finalizar_resposta(mensagem), personalizar=False)
    return True


_FEATURE_PAUSE = re.compile(r"\b(?:pausa|pausar|pause|suspend\w*)\b")
_FEATURE_RESUME = re.compile(r"\b(?:retoma|retomar|retome|despausa\w*|continua\w*)\b")
_FEATURE_MINUTES = re.compile(r"\bpor\s+(\d+)\s*(min|minutos?|h|horas?)\b")
_FEATURE_STATUS = re.compile(
    r"\b(?:status|estado)\s+(?:das?\s+)?(?:skills?|funcionalidades|funcoes|recursos)\b"
)
_FEATURE_WHY = re.compile(r"\bpor\s*que\b.*\b(?:pausad\w*|desativad\w*|parad\w*|desligad\w*)\b")
_FEATURE_PROFILE = re.compile(r"\b(?:perfil|modo)\s+(economic\w*|equilibrad\w*|complet\w*|padrao|auto\w*)\b")


def _handle_feature_manager_command(normalized):
    """Pausar/retomar/consultar funcionalidades por voz ou texto."""
    manager = features.get_manager()
    if _FEATURE_STATUS.search(normalized):
        linhas = []
        for nome in features.FEATURES:
            st = manager.status(nome)
            if st["state"] != "ativa":
                linhas.append(f"{st['label']}: {st['state']} ({st['reason']})")
        perfil = manager.effective_profile()
        texto = f"Perfil {perfil}. " + (
            "; ".join(linhas) if linhas else "Todas as funcionalidades estão ativas."
        )
        responder(texto, personalizar=False)
        return True
    perfil = _FEATURE_PROFILE.search(normalized)
    if perfil and re.search(r"\b(?:usa|use|ativa|muda|troca|coloca|liga)\w*\b", normalized):
        nome = {"econ": "economica", "equi": "equilibrada", "comp": "completa",
                "padr": "padrao", "auto": "auto"}[perfil.group(1)[:4]]
        manager.set_profile(nome)
        responder(f"Perfil de recursos alterado para {nome}.", personalizar=False)
        return True
    pausing = bool(_FEATURE_PAUSE.search(normalized))
    resuming = bool(_FEATURE_RESUME.search(normalized))
    asking = bool(_FEATURE_WHY.search(normalized))
    if not (pausing or resuming or asking):
        return False
    feature = features.resolve(normalized)
    if feature is None:
        return False
    if asking:
        st = manager.status(feature.name)
        motivo = st["reason"] or "não está pausada"
        responder(f"{feature.label.capitalize()}: {st['state']}, {motivo}.", personalizar=False)
    elif pausing:
        minutos = None
        match = _FEATURE_MINUTES.search(normalized)
        if match:
            minutos = float(match.group(1)) * (60 if match.group(2).startswith("h") else 1)
        manager.pause(feature.name, minutes=minutos, reason="pausada por comando")
        quando = f" por {minutos:g} minutos" if minutos else " até você pedir para retomar"
        responder(f"{feature.label.capitalize()} pausada{quando}.", personalizar=False)
    else:
        manager.resume(feature.name)
        responder(f"{feature.label.capitalize()} retomada.", personalizar=False)
    return True


def _handle_session_feature_command(comando):
    global session_attention_enabled, session_screen_complaints_enabled

    normalized = _normalize_feature_command(comando)
    if _handle_typing_monitor_command(normalized):
        return True
    if _handle_feature_manager_command(normalized):
        return True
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


def _handle_natural_whatsapp_command(comando):
    """Handle simple send-message phrases without asking the model to route them."""
    global pending_whatsapp_action

    match = re.match(
        r"^\s*(?:por favor\s+)?(?:manda(?:r)?|mande|envia(?:r)?|envie)\s+(.+?)\s+"
        r"(?:(?:para|pra)\s+(?:(?:o|a)\s+)?|pro\s+)(.+?)"
        r"(?:\s+(?:no|na)\s+whatsapp)?\s*[.!?]*\s*$",
        comando,
        flags=re.IGNORECASE,
    )
    if not match:
        return False
    message, contact = (part.strip() for part in match.groups())
    if not message or not contact:
        return False

    try:
        prepared = prepare_whatsapp_message(contact, message)
    except WhatsAppError as error:
        responder(str(error), personalizar=False)
        return True
    if prepared.get("status") == "ambiguous":
        responder(
            "Há mais de um contato possível: "
            + ", ".join(prepared["contacts"])
            + ". Diga o nome completo.",
            personalizar=False,
        )
        return True

    pending_whatsapp_action = (
        prepared,
        time.monotonic() + WHATSAPP_CONFIRMATION_SECONDS,
    )
    responder(
        f"Vou preparar para {prepared['contact']}: '{prepared['message']}'. "
        "Posso abrir o WhatsApp?",
        personalizar=False,
    )
    return True


def _autonomy_action_matches_request(acao, comando):
    normalized = _normalize_feature_command(comando)
    stop_verbs = r"(?:desativ\w*|deslig\w*|pare|parar|stop|disable)"
    pause_verbs = r"(?:pause|pausar|pare|parar|interromp\w*)"
    resume_verbs = r"(?:retome|retoma|retomar|continue|continua|continuar|resume|resumir)"
    subjects = r"(?:autonomia|estudos?|atividades? autonomas?)"

    if acao == "AUTONOMY_STOP":
        return bool(
            re.search(rf"\b{stop_verbs}\b.{{0,40}}\b{subjects}\b", normalized)
            or re.search(rf"\b{subjects}\b.{{0,40}}\b{stop_verbs}\b", normalized)
            or re.search(r"\bpare suas atividades\b", normalized)
        )
    if acao == "AUTONOMY_PAUSE":
        return bool(
            re.search(rf"\b{pause_verbs}\b.{{0,40}}\b{subjects}\b", normalized)
            or re.search(rf"\b{subjects}\b.{{0,40}}\b{pause_verbs}\b", normalized)
            or re.search(r"\bpare suas atividades\b", normalized)
        )
    if acao == "AUTONOMY_RESUME":
        return bool(
            re.search(rf"\b{resume_verbs}\b.{{0,40}}\b{subjects}\b", normalized)
            or re.search(rf"\b{subjects}\b.{{0,40}}\b{resume_verbs}\b", normalized)
        )
    if acao == "AUTONOMY_DO_ONE":
        return bool(
            re.search(r"\bfa[cç]a algo interessante\b|\bescolh\w* algo\b", normalized)
            or re.search(r"\b(?:estude|estuda|aprenda|aprende)\b", normalized)
        )
    if acao == "AUTONOMY_LUCAS_SEARCH":
        return bool(
            re.search(r"\b(?:pesquise|pesquisar|procure|procurar|busque|buscar)\b", normalized)
            and re.search(r"\b(?:interesse|interesses|assunto|tema)\b", normalized)
        )
    if acao == "AUTONOMY_GITHUB_SEARCH":
        return bool(
            re.search(r"\bgithub\b", normalized)
            and re.search(r"\b(?:projeto|projetos|procure|buscar|busque|pesquise)\b", normalized)
        )
    if acao.startswith("AUTONOMY_LEARN|"):
        return bool(
            re.search(r"\b(?:aprenda|aprender|estude|estudar|pesquise|pesquisar)\b", normalized)
        )
    return False


def _processar_comando(comando):
    global modo_voz, pending_critical_action, pending_whatsapp_action, pending_browser_action
    if _shutdown_in_progress.is_set():
        return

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
    if _handle_pending_browser_action(comando):
        return
    if _handle_session_feature_command(comando):
        return
    if _handle_natural_whatsapp_command(comando):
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

    is_login_command = (
        normalized_sync == "login" or normalized_sync.startswith("login ")
        or normalized_sync == "cadastro" or normalized_sync.startswith("cadastro ")
    )
    if is_login_command and getattr(_output, "sink", None) is not None:
        responder(
            "Login e cadastro só pelo terminal; não vou pedir senha pelo Discord.",
            personalizar=False,
        )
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

    autonomy_side_effect = (
        acao in {
            "AUTONOMY_DO_ONE",
            "AUTONOMY_PAUSE",
            "AUTONOMY_RESUME",
            "AUTONOMY_STOP",
            "AUTONOMY_LUCAS_SEARCH",
            "AUTONOMY_GITHUB_SEARCH",
        }
        or acao.startswith("AUTONOMY_LEARN|")
    )
    if autonomy_side_effect and not _autonomy_action_matches_request(acao, comando):
        responder(
            "Não alterei nem iniciei a autonomia: esse comando não pediu isso claramente.",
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
            f"Lembrete anotado: {lembrete['title']}, em {data} às {horario}."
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
        try:
            matches = search_whatsapp_contacts(name)
        except WhatsAppError as error:
            responder(f"Não consegui pesquisar no WhatsApp Web: {error}")
            return
        if not matches:
            responder(f"Não encontrei {name} nos contatos/conversas do WhatsApp Web.")
        else:
            responder(f"Primeiro contato encontrado no WhatsApp: {matches[0]}.")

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

    elif acao.startswith("CLOSE_PROGRAM"):
        partes = acao.split(maxsplit=1)
        if len(partes) > 1:
            responder(close_program(partes[1]))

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
        from .app_logging import log_event
        log_event("search_started", query_length=len(query))

        try:
            resultados = search_web(query) or []
        except Exception as error:
            print(f"[Betty] A busca web falhou: {error}")
            log_event("search_failed", level=40, error=str(error))
            resultados = []

        if not resultados:
            resultado = "Não consegui pesquisar na web agora."
            log_event("search_empty")
            responder(resultado)
            return

        try:
            resumo = summarize_search(query, resultados)
        except RuntimeError as error:
            print(f"[Betty] Falha ao resumir a pesquisa: {error}")
            log_event("search_summary_failed", level=40, error=str(error))
            responder(
                finalizar_resposta(
                    "Não consegui resumir os resultados com o modelo local."
                ),
                personalizar=False,
            )
            return

        print(f"[Betty] {resumo}")
        log_event("search_completed", result_count=len(resultados), response_length=len(resumo))
        _append_history("Betty", resumo)
        _emit(resumo)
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

    elif acao == "AUTONOMY_STATUS":
        status = _get_autonomy_manager().status()
        if status["active"]:
            active = status["active"]
            responder(
                f"Estou estudando {active['topic']} ({active['category']}). "
                f"Autonomia {'ativada' if status['enabled'] else 'desativada'}.",
                personalizar=False,
            )
        elif status["enabled"] and status["paused"]:
            responder("Meus estudos estão pausados.", personalizar=False)
        elif status["enabled"]:
            responder(
                "A autonomia está ativada; aguardarei o próximo intervalo configurado.",
                personalizar=False,
            )
        else:
            responder("Não há atividade autônoma em andamento.", personalizar=False)

    elif acao == "AUTONOMY_STUDYING":
        status = _get_autonomy_manager().status()
        active = status["active"]
        if active:
            responder(
                f"Estou estudando {active['topic']}, por {active['category']}.",
                personalizar=False,
            )
        else:
            latest = activity_history(1)
            responder(
                f"No momento estou sem uma atividade ativa. "
                f"Autonomia {'ativada' if status['enabled'] and not status['paused'] else 'pausada ou desativada'}."
                + (f" Minha última atividade foi {latest[-1]['topic']}." if latest else ""),
                personalizar=False,
            )

    elif acao == "AUTONOMY_LEARNED_TODAY":
        records = knowledge_learned_today()
        if not records:
            responder("Ainda não registrei aprendizados hoje.", personalizar=False)
        else:
            responder(
                "Hoje registrei: "
                + "; ".join(
                    f"{item['subject']} ({item.get('evidence_status', 'unverified')})"
                    for item in records[:8]
                ),
                personalizar=False,
            )

    elif acao == "AUTONOMY_DISCOVERIES":
        records = recent_discoveries(5)
        if not records:
            responder("Ainda não registrei descobertas.", personalizar=False)
        else:
            responder(
                "Descobertas recentes: "
                + "; ".join(
                    f"{item['subject']}: "
                    f"{item.get('explanation') or 'fontes reunidas; revisão pendente'}"
                    for item in records
                ),
                personalizar=False,
            )

    elif acao == "AUTONOMY_PROJECTS":
        responder(describe_projects(), personalizar=False)

    elif acao == "AUTONOMY_LUCAS_SEARCH":
        _get_autonomy_manager().request_activity(owner="lucas")
        responder("Vou pesquisar um assunto do seu perfil em segundo plano.", personalizar=False)

    elif acao == "AUTONOMY_GITHUB_SEARCH":
        _get_autonomy_manager().request_activity(owner="lucas", mode="projects")
        responder(
            "Vou procurar projetos relacionados aos seus interesses. "
            "A atividade verificará páginas acessíveis, sem executar código externo.",
            personalizar=False,
        )

    elif acao == "AUTONOMY_LUCAS_HISTORY":
        records = lucas_research_history(8)
        if not records:
            responder("Ainda não há pesquisas autônomas registradas sobre seus interesses.", personalizar=False)
        else:
            responder(
                "Pesquisas sobre seus interesses: "
                + "; ".join(
                    f"{item['topic']} ({item.get('state', 'sem estado')})"
                    for item in records
                ),
                personalizar=False,
            )

    elif acao.startswith("AUTONOMY_LEARN|"):
        topic = acao.partition("|")[2].strip()
        owner = "lucas"
        try:
            add_interest(
                topic,
                owner="lucas",
                state="learning",
                source="explicit_learning_request",
            )
        except ValueError:
            owner = None
        _get_autonomy_manager().request_activity(
            owner=owner, topic=topic, mode="concept"
        )
        responder(f"Vou estudar {topic} em segundo plano e guardar as fontes.", personalizar=False)

    elif acao == "INTEREST_LIST":
        interests = get_interests("lucas")
        responder(
            "Seus interesses ativos: "
            + (", ".join(item["name"] for item in interests[:30]) if interests else "nenhum cadastrado"),
            personalizar=False,
        )

    elif acao.startswith("INTEREST_ADD|"):
        topic = acao.partition("|")[2].strip()
        try:
            interest = add_interest(topic, source="user_explicit")
        except ValueError as error:
            responder(f"Não cadastrei esse interesse: {error}", personalizar=False)
        else:
            responder(f"Adicionei {interest['name']} aos seus interesses.", personalizar=False)

    elif acao.startswith("INTEREST_REMOVE|"):
        topic = acao.partition("|")[2].strip()
        responder(
            "Removi o assunto das novidades; o histórico foi preservado."
            if remove_interest(topic)
            else "Não encontrei esse interesse.",
            personalizar=False,
        )

    elif acao.startswith("INTEREST_CORRECT|"):
        _, old_name, new_name = acao.split("|", 2)
        try:
            changed = rename_interest(old_name, new_name)
        except ValueError as error:
            responder(f"Não corrigi o interesse: {error}", personalizar=False)
        else:
            responder("Interesse corrigido." if changed else "Não encontrei esse interesse.", personalizar=False)

    elif acao.startswith("INTEREST_PROGRESS|"):
        _, topic, progress = acao.split("|", 2)
        responder(
            "Atualizei o progresso do assunto."
            if update_interest_progress(topic, progress)
            else "Não encontrei esse interesse para atualizar.",
            personalizar=False,
        )

    elif acao == "AUTONOMY_DO_ONE":
        _get_autonomy_manager().request_activity()
        responder(
            "Escolhi uma atividade para fazer em segundo plano. "
            "Pode perguntar o que estou estudando.",
            personalizar=False,
        )

    elif acao == "AUTONOMY_PAUSE":
        _get_autonomy_manager().pause()
        responder("Parei as atividades autônomas; posso continuar quando você pedir.", personalizar=False)

    elif acao == "AUTONOMY_RESUME":
        _get_autonomy_manager().resume()
        responder(
            "Retomei os estudos autônomos. A primeira atividade respeitará o intervalo inicial configurado.",
            personalizar=False,
        )

    elif acao == "AUTONOMY_STOP":
        _get_autonomy_manager().stop()
        responder("Autonomia desativada. Nenhuma nova atividade será iniciada.", personalizar=False)

    elif acao.startswith("BROWSER_OPEN|"):
        target = acao.partition("|")[2].strip()
        responder(open_personal_site(target))

    elif acao.startswith("BROWSER_SEARCH|"):
        query = acao.partition("|")[2].strip()
        results = search_browser(query, max_results=5)
        if results:
            lines = [
                f"{item['number']}. {item['title']} — {item['url']}"
                for item in results[:5]
            ]
            responder("Resultados: " + " ".join(lines))
        else:
            responder("Não consegui encontrar resultados no Mojeek pelo Firefox da Betty.")

    elif acao.startswith("BROWSER_CLICK_TEXT|"):
        text = acao.partition("|")[2].strip()
        responder("Clique realizado." if click_text(text) else f"Não encontrei '{text}'.")

    elif acao.startswith("BROWSER_CLICK|"):
        selector = acao.partition("|")[2].strip()
        responder("Clique realizado." if click_element(selector) else "Não encontrei esse elemento.")

    elif acao.startswith("BROWSER_RESULT|"):
        number = acao.partition("|")[2].strip()
        responder(
            f"Resultado {number} aberto."
            if click_result(number)
            else "Esse resultado não está disponível. Faça uma pesquisa novamente."
        )

    elif acao.startswith("BROWSER_TYPE|"):
        _, selector, text = acao.split("|", 2)
        responder("Texto digitado." if type_text(selector, text) else "Não encontrei o campo.")

    elif acao.startswith("BROWSER_CLEAR_TYPE|"):
        _, selector, text = acao.split("|", 2)
        responder("Campo preenchido." if clear_and_type(selector, text) else "Não encontrei o campo.")

    elif acao == "BROWSER_READ":
        page = read_page()
        if page.get("error"):
            responder("Não consegui ler a página atual.")
        elif page.get("text"):
            responder(page["text"][:3000])
        else:
            responder("A página não possui texto visível útil.")

    elif acao == "BROWSER_RESULTS":
        results = get_search_results()
        if not results:
            responder("Não há resultados numerados disponíveis.")
        else:
            responder("Resultados: " + " ".join(
                f"{item['number']}. {item['title']} — {item['url']}"
                for item in results[:10]
            ))

    elif acao == "BROWSER_LINKS":
        links = get_links()
        responder("Links: " + " ".join(f"{item['title']} — {item['url']}" for item in links[:10]) if links else "Não encontrei links relevantes.")

    elif acao == "BROWSER_STRUCTURE":
        structure = get_page_structure()
        responder(
            f"Estrutura: título {structure.get('title') or 'indisponível'}; "
            f"{structure.get('links', 0)} links; "
            f"{structure.get('forms', 0)} formulários."
        )

    elif acao.startswith("BROWSER_READ_ELEMENT|"):
        selector = acao.partition("|")[2].strip()
        text = read_element(selector)
        responder(text if text else "Não encontrei o elemento ou ele está vazio.")

    elif acao == "BROWSER_BACK":
        responder("Voltei para a página anterior." if go_back() else "Não consegui voltar.")

    elif acao == "BROWSER_FORWARD":
        responder("Avancei." if go_forward() else "Não consegui avançar.")

    elif acao == "BROWSER_REFRESH":
        responder("Página atualizada." if refresh_page() else "Não consegui atualizar.")

    elif acao == "BROWSER_NEW_TAB":
        responder("Nova aba aberta." if new_tab() else "Não consegui abrir uma nova aba.")

    elif acao == "BROWSER_CLOSE_TAB":
        responder("Aba atual fechada." if close_tab() else "Não consegui fechar a aba.")

    elif acao.startswith("BROWSER_SWITCH_TAB|"):
        number = acao.partition("|")[2].strip()
        responder(f"Aba {number} ativada." if switch_tab(number) else "Essa aba não existe.")

    elif acao == "BROWSER_CLOSE":
        responder("Fechei o Firefox da Betty." if close_browser() else "Não consegui fechar o Firefox da Betty.")

    elif acao.startswith("BROWSER_SCROLL|"):
        parts = acao.split("|", 2)
        responder("Página rolada." if scroll_page(parts[1], int(parts[2])) else "Não consegui rolar a página.")

    elif acao.startswith("BROWSER_PRESS|"):
        key = acao.partition("|")[2].strip()
        responder("Tecla pressionada." if press_key(key) else "Não consegui pressionar a tecla.")

    elif acao.startswith("BROWSER_SUBMIT|"):
        selector = acao.partition("|")[2].strip()
        try:
            page_context = f"{get_current_url()} | {get_page_title()}"
        except Exception:
            page_context = ""
        pending_browser_action = (
            selector,
            time.monotonic() + BROWSER_CONFIRMATION_SECONDS,
            page_context,
        )
        responder(
            "Confirmar o envio pode publicar ou transmitir dados. "
            "Responda confirmar envio ou cancelar.",
            personalizar=False,
        )

    elif acao.startswith("BROWSER_SELECT|"):
        _, selector, value = acao.split("|", 2)
        responder("Opção selecionada." if select_option(selector, value) else "Não consegui selecionar a opção.")

    elif acao.startswith("BROWSER_DOUBLE_CLICK|"):
        selector = acao.partition("|")[2].strip()
        responder("Duplo clique realizado." if double_click_element(selector) else "Não encontrei o elemento.")

    elif acao.startswith("BROWSER_HOVER|"):
        selector = acao.partition("|")[2].strip()
        responder("Cursor posicionado." if hover_element(selector) else "Não encontrei o elemento.")

    elif acao == "BROWSER_URL":
        url = get_current_url()
        responder(url if url else "Nenhuma página está aberta no Firefox da Betty.")

    elif acao == "BROWSER_TITLE":
        title = get_page_title()
        responder(title if title else "Nenhuma página está aberta no Firefox da Betty.")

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
        _emit(resposta)


def _notify_discord(texto):
    """Envia um aviso espontâneo ao Discord, se a integração estiver ativa."""
    try:
        from .skills.discordia import send_to_discord
    except Exception:
        return False
    try:
        return send_to_discord(texto)
    except Exception as error:
        print(f"[Betty Discord] Falha ao enviar aviso: {error}")
        return False


OLLAMA_HEALTH_INTERVAL = 60.0


def _monitor_ollama_health():
    """Avisa (terminal, log e Discord) quando o Ollama cai ou volta."""
    from .health import ollama_models

    online = None
    while not shutdown_requested.is_set():
        if not features.should_run("ollama_health"):
            shutdown_requested.wait(60)
            continue
        current = ollama_models(timeout=3) is not None
        if online is not None and current != online:
            if current:
                mensagem = "O Ollama voltou. Já posso pensar de novo, eu diria."
            else:
                mensagem = "O Ollama está indisponível; minhas respostas inteligentes vão falhar até ele voltar."
            print(f"[Betty] {mensagem}")
            log_event("ollama_status_changed", online=current)
            _notify_discord(mensagem)
        online = current
        shutdown_requested.wait(features.interval("ollama_health", OLLAMA_HEALTH_INTERVAL) or OLLAMA_HEALTH_INTERVAL)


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
                print(f"[Betty] Erro ao executar o comando: {type(error).__name__}: {error}")
                responder(
                    "Algo quebrou enquanto eu fazia isso. O erro foi registrado no log, eu diria.",
                    personalizar=False,
                )
            else:
                log_event(
                    "command_completed",
                    duration=round(time.monotonic() - started, 3),
                )
        finally:
            _active_user_thread_id = previous_user_thread_id
            task_in_progress.clear()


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

    if modo_voz and features.should_run("voice") and not (
        is_speaking.is_set()
        or audio_queue.unfinished_tasks > 0
        or voice_listener_active.is_set()
    ):
        voice_listener_active.set()
        voice_listener_thread = threading.Thread(
            target=_listen_for_voice_command,
            name="betty-voice",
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
        texto_final = finalizar_resposta(mensagem)
        _notify_discord(f"⏰ {texto_final}")
        responder(texto_final, personalizar=False)
    finally:
        task_in_progress.clear()


def run():
    global battery_available, _resource_monitor, _shutdown_full_sync, _autonomy_manager
    from .cli import dispatch
    exit_code = dispatch(sys.argv[1:])
    if exit_code is not None:
        raise SystemExit(exit_code)
    _shutdown_full_sync = True
    _shutdown_in_progress.clear()
    from .app_logging import configure_logging, log_event
    configure_logging()
    log_event("application_started")

    if is_android():
        from .android import run_android
        run_android()
        return

    keyboard_shutdown = False
    original_sigint_handler = signal.getsignal(signal.SIGINT)

    # Expose text input immediately; optional services can take time to start.
    text_input_thread = threading.Thread(
        target=_read_text_commands,
        name="betty-text-input",
        daemon=True,
    )
    text_input_thread.start()

    try:
        initialize_application_index()
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print(f"[Betty] Não foi possível carregar o índice de aplicativos: {error}")

    battery_available = has_battery()

    try:
        from .memory_store import get_store
        memoria = get_store()
        removidas = memoria.purge_expired() + memoria.consolidate()
        if removidas:
            log_event("memory_maintenance", removed=removidas)
    except Exception as error:
        print(f"[Betty] Memória estruturada indisponível: {error}")

    try:
        from .sync_service import get_sync
        sync_client, _ = get_sync()
        if sync_client and sync_client.recover_session():
            print("[Betty] Sessão Supabase recuperada.")
    except Exception as error:
        print(f"[Betty] Supabase indisponível em modo local: {error}")

    try:
        from .ollama_shutdown import ensure_managed_ollama
        if ensure_managed_ollama():
            print("[Betty] Ollama local iniciado pela Betty; será encerrado apenas pela Betty.")
    except Exception as error:
        print(f"[Betty] Não foi possível verificar ou iniciar o Ollama gerenciado: {error}")

    def resource_shutdown(reason: str) -> None:
        global _shutdown_full_sync
        if _shutdown_in_progress.is_set():
            print(f"[Betty] Encerramento crítico já em andamento: {reason}")
            return
        _shutdown_full_sync = True
        _shutdown_in_progress.set()
        print(f"[Betty] Encerramento seguro solicitado: {reason}")
        log_event("critical_shutdown", level=40, reason=reason)
        shutdown_requested.set()
        stop_voice_listener.set()
        try:
            browser_was_open = bool(get_current_url())
            close_browser()
            if browser_was_open:
                print("[Betty] Sessão Firefox da Betty encerrada para liberar recursos.")
        except Exception as error:
            print(f"[Betty] Falha ao encerrar Firefox exclusivo na proteção crítica: {error}")
        if _resource_monitor:
            _resource_monitor.stop()
        if _autonomy_manager:
            _autonomy_manager.shutdown()
        try:
            from .sync_service import stop_auto_sync
            stop_auto_sync()
        except Exception as error:
            print(f"[Betty] Não foi possível parar a sincronização automática: {error}")

    try:
        from .resource_monitor import ResourceMonitor
        _resource_monitor = ResourceMonitor(
            announce=lambda message: (_notify_discord(f"⚠️ {message}"), speak(message)),
            shutdown=resource_shutdown,
        )
        intervalo_atual = getattr(_resource_monitor, "check_interval", None)
        if isinstance(intervalo_atual, (int, float)):
            _resource_monitor.check_interval = max(
                intervalo_atual,
                features.interval("resource_monitor", intervalo_atual) or 0,
            )
        _resource_monitor.start()
        if not _resource_monitor.available:
            print(f"[Betty] {_resource_monitor.error}")
    except Exception as error:
        print(f"[Betty] Não foi possível iniciar a proteção de recursos: {error}")

    _autonomy_manager = _get_autonomy_manager()
    autonomy_status = _autonomy_manager.status()
    if autonomy_status["enabled"] and not autonomy_status["paused"]:
        _autonomy_manager.resume()
        print("[Betty Autonomy] Atividades autônomas retomadas após inicialização.")

    if battery_available:
        print("[Betty] Bateria detectada; monitoramento ativado.")
    else:
        print("[Betty] Bateria não detectada; funções de bateria desativadas.")

    from .skills.registry import safe_thread

    def _betty_busy():
        return (
            task_in_progress.is_set()
            or screen_task_in_progress.is_set()
            or is_speaking.is_set()
            or audio_queue.unfinished_tasks > 0
        )

    # Cada serviço de fundo é supervisionado: se cair, é reiniciado com backoff
    # em vez de morrer em silêncio ou derrubar a Betty.
    safe_thread(facial_check, name="facial-check", stop_event=shutdown_requested)
    safe_thread(
        monitor,
        name="monitor",
        kwargs={"check_battery": battery_available},
        stop_event=shutdown_requested,
    )
    safe_thread(monitor_screen, name="screen-monitor", stop_event=shutdown_requested)
    safe_thread(monitor_mouse_activity, name="input-activity", stop_event=shutdown_requested)
    if sys.platform.startswith("linux"):
        from .skills.typing.monitor import monitor_typing
        safe_thread(monitor_typing, name="typing", stop_event=shutdown_requested)
    safe_thread(
        monitor_attention,
        name="attention",
        args=(
            _betty_busy,
            mouse_active_within,
            lambda: session_attention_enabled and features.should_run("attention"),
        ),
        stop_event=shutdown_requested,
    )
    if features.should_run("discord"):
        try:
            from .skills.discordia import start_discord
            start_discord(executar_comando_remoto)
        except Exception as error:
            print(f"[Betty] Integração com o Discord indisponível: {error}")
    else:
        print(f"[Betty] Discord: {features.get_manager().status('discord')['reason']}.")
    safe_thread(
        monitor_reminders,
        name="reminders",
        args=(_betty_busy, lambda lembretes: _announce_reminders(lembretes)),
        kwargs={"interval": int(features.interval("reminders", 15) or 15)},
        stop_event=shutdown_requested,
    )
    perfil = features.get_manager().effective_profile()
    print(f"[Betty] Perfil de recursos: {perfil} (betty skills mostra o estado de cada funcionalidade).")
    safe_thread(_monitor_ollama_health, name="ollama-health", stop_event=shutdown_requested)

    try:
        while True:
            if shutdown_requested.is_set():
                break
            _command_ready.clear()
            main()
            if voice_commands.empty() and text_commands.empty():
                _command_ready.wait(MAIN_IDLE_WAIT)

    except KeyboardInterrupt:
        keyboard_shutdown = True
        _shutdown_full_sync = False
        shutdown_requested.set()
        # One Ctrl+C starts shutdown; later Ctrl+C presses must not abort cleanup.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    finally:
        shutdown_requested.set()
        stop_voice_listener.set()
        if _autonomy_manager is not None:
            autonomy_status = _autonomy_manager.status()
            if autonomy_status["enabled"] or autonomy_status["active"]:
                _autonomy_manager.shutdown()
        if not is_android():
            try:
                close_browser()
            except Exception as error:
                print(f"[Betty Browser] Falha ao encerrar durante shutdown: {error}")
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
            sync_timeout = max(
                0.0,
                float(__import__("os").environ.get("BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS", "8")),
            )
            if keyboard_shutdown:
                sync_timeout = min(sync_timeout, 2.0)
            sync_closed = shutdown_sync(
                timeout=sync_timeout,
                full_sync=_shutdown_full_sync,
            )
        except Exception as error:
            sync_closed = False
            print(f"[Betty] Não foi possível fechar a sincronização: {error}")
        if not sync_closed:
            print(
                "[Betty] Sincronização final não confirmada; "
                "a fila offline foi preservada para a próxima inicialização."
            )
        try:
            from .ollama_shutdown import shutdown_managed_ollama
            ollama_closed = shutdown_managed_ollama(timeout=5.0)
            if not ollama_closed:
                print("[Betty] Não foi possível confirmar o encerramento do Ollama gerenciado.")
        except Exception as error:
            print(f"[Betty] Não foi possível encerrar o Ollama gerenciado: {error}")
        if _resource_monitor:
            _resource_monitor.record_shutdown_result(sync_closed)
        log_event("application_stopped", sync_closed=sync_closed)
        print("\n[Betty] encerrada com segurança. Eu diria")
        if keyboard_shutdown:
            signal.signal(signal.SIGINT, original_sigint_handler)
        

if __name__ == "__main__":
    run()
