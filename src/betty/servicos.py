"""Serviços de fundo da Betty e a ligação com a autonomia.

Monitores periódicos (bateria, tela, Ollama), anúncios (lembretes,
descobertas), avisos no Discord e a inicialização/encerramento dos serviços.
Como em ``commands``, o estado e as skills são lidos de ``betty.main`` na hora
da chamada (``app()``), para haver um único lugar com o estado da sessão.
"""

from __future__ import annotations

import os
import random
import time

from . import features
from .commands import app

SCREEN_PRESENCE_WINDOW = 10 * 60
OLLAMA_HEALTH_INTERVAL = 60.0
DISCOVERY_ANNOUNCE_INTERVAL = 6 * 60 * 60


# --- Discord -----------------------------------------------------------------

def notify_discord(texto):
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


# --- Ocupação e autonomia ----------------------------------------------------

def betty_busy():
    """A Betty está atendendo, falando ou analisando a tela?"""
    b = app()
    if b.is_android():
        return b.task_in_progress.is_set()
    return bool(
        b.task_in_progress.is_set()
        or b.screen_task_in_progress.is_set()
        or b.is_speaking.is_set()
        or b.audio_queue.unfinished_tasks > 0
    )


def autonomy_announce(record):
    """Anuncia uma descoberta só se for bem fundamentada e não repetida."""
    b = app()
    sources = record.get("sources", [])
    if (
        b._autonomy_busy()
        or record.get("interest_owner") != "lucas"
        or record.get("evidence_status") != "source_supported"
        or record.get("confidence", 0) < 0.75
        or len({item.get("url") for item in sources if isinstance(item, dict)}) < 2
    ):
        return
    explanation = str(record.get("explanation", "")).strip()
    if not explanation:
        return
    with b._autonomy_announcement_lock:
        previous = b.get_memory("autonomy:last_discovery_announcement")
        try:
            if time.time() - float(previous) < DISCOVERY_ANNOUNCE_INTERVAL:
                return
        except (TypeError, ValueError):
            pass
        b.save_memory("autonomy:last_discovery_announcement", time.time())
    message = (
        f"Lucas, encontrei algo interessante sobre {record.get('subject', 'um assunto')}: "
        f"{explanation[:320]}"
    )
    print(f"[Betty] {message}")
    b._notify_discord(f"🔎 {message}")
    if not b.is_android():
        b.speak(message)


def get_autonomy_manager():
    b = app()
    if b._autonomy_manager is None:
        manager = b.AutonomyManager(
            resource_status=lambda: (
                b._resource_monitor.status() if b._resource_monitor is not None else None
            ),
            is_busy=lambda: b._autonomy_busy() or autonomy_blocked_by_context(),
            announce=b._autonomy_announce,
            should_run=lambda: features.should_run("autonomy"),
        )
        intervalo = features.interval("autonomy")
        if intervalo:
            manager.interval_seconds = max(manager.interval_seconds, intervalo)
        b._autonomy_manager = manager
    return b._autonomy_manager


# --- Contexto ----------------------------------------------------------------

def autonomy_blocked_by_context() -> bool:
    """Jogo, reunião ou pouco recurso livre: a autonomia espera (tela bloqueada não)."""
    contexto = _context()
    return bool(contexto and (contexto.gaming or contexto.meeting or contexto.low_resources))


def _context():
    try:
        from .contexto import current_context

        return current_context()
    except Exception:
        return None


def context_is_quiet() -> bool:
    """Reunião, jogo ou tela bloqueada: nada espontâneo deve começar."""
    contexto = _context()
    return bool(contexto and contexto.should_stay_quiet)


def context_silences_voice() -> bool:
    contexto = _context()
    return bool(contexto and contexto.should_not_speak)


# --- Monitores periódicos ----------------------------------------------------

def monitor_battery(*, check_battery: bool):
    if not check_battery:
        return  # sem bateria não há o que monitorar: a thread não precisa existir
    b = app()
    while not b.shutdown_requested.is_set():
        bateria = b.battery_check() if features.should_run("battery_monitor") else None
        if bateria:
            print(f"[Betty] {bateria}")
            b.speak(bateria)
        b.shutdown_requested.wait(features.interval("battery_monitor", 40) or 40)


def screen_monitor_skip_reason():
    """Motivo para adiar o comentário periódico da tela (nada é desativado)."""
    b = app()
    if not b.session_screen_complaints_enabled:
        return "desativado nesta sessão"
    if not features.should_run("screen_monitor"):
        return "pausado/desativado no gerenciador"
    pressure = features.memory_pressure()
    if pressure:
        return pressure
    try:
        from .skills.mouse_activity import activity_backend

        if activity_backend() and not b.mouse_active_within(SCREEN_PRESENCE_WINDOW):
            return "usuário ausente"
    except Exception:
        pass
    try:
        from .contexto import current_context

        contexto = current_context()
        if contexto.should_stay_quiet:
            return contexto.reason
    except Exception:
        pass
    if b.task_in_progress.is_set() or b.is_speaking.is_set():
        return "Betty ocupada"
    return None


def comment_screen_once():
    b = app()
    b.screen_task_in_progress.set()
    try:
        descricao = b.analyze_screen()
        if not descricao:
            print("[Betty] A análise da tela não retornou uma descrição.")
            return
        b.responder(b.comentar_tela(descricao), personalizar=False)
    except Exception as error:
        print(f"[Betty] Erro ao analisar a tela: {error}")
    finally:
        b.screen_task_in_progress.clear()


def monitor_screen():
    b = app()
    while not b.shutdown_requested.is_set():
        media = features.interval("screen_monitor", 20 * 60) or 20 * 60
        if b.shutdown_requested.wait(random.uniform(media * 0.5, media * 1.5)):
            return
        if b._screen_monitor_skip_reason():
            continue
        with features.heavy_task("screen-monitor") as livre:
            if livre:  # senão outra tarefa pesada (Qwen/visão/navegador) está em andamento
                b._comentar_tela_periodicamente()


def monitor_ollama_health():
    """Avisa (terminal, log e Discord) quando o Ollama cai ou volta."""
    from .health import ollama_models

    b = app()
    online = None
    while not b.shutdown_requested.is_set():
        if not features.should_run("ollama_health"):
            b.shutdown_requested.wait(60)
            continue
        current = ollama_models(timeout=3) is not None
        if online is not None and current != online:
            if current:
                mensagem = "O Ollama voltou. Já posso pensar de novo, eu diria."
            else:
                mensagem = (
                    "O Ollama está indisponível; minhas respostas inteligentes "
                    "vão falhar até ele voltar."
                )
            print(f"[Betty] {mensagem}")
            b.log_event("ollama_status_changed", online=current)
            b._notify_discord(mensagem)
        online = current
        b.shutdown_requested.wait(
            features.interval("ollama_health", OLLAMA_HEALTH_INTERVAL) or OLLAMA_HEALTH_INTERVAL
        )


def announce_reminders(lembretes):
    b = app()
    b.task_in_progress.set()
    try:
        itens = ", ".join(
            f"{lembrete['title']}, agendado para {lembrete['due_at'].replace('T', ' às ')}"
            for lembrete in lembretes
        )
        mensagem = (
            f"Mestre, está na hora de {itens}. Não me faça repetir, "
            "criatura problemática, eu diria."
        )
        texto_final = b.finalizar_resposta(mensagem)
        avatar_react("surprised", 2.0)
        b._notify_discord(f"⏰ {texto_final}")
        if context_silences_voice():
            from .sistema_operacional import notify

            print(f"[Betty] {texto_final}")
            notify("Lembrete", texto_final, urgency=2)
        else:
            b.responder(texto_final, personalizar=False)
    finally:
        b.task_in_progress.clear()


# --- Inicialização -----------------------------------------------------------

def prepare_storage():
    """Índice de aplicativos, memória v2, sessão Supabase e Ollama gerenciado."""
    import sqlite3

    b = app()
    try:
        b.initialize_application_index()
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print(f"[Betty] Não foi possível carregar o índice de aplicativos: {error}")

    try:
        from .memory_store import get_store

        memoria = get_store()
        removidas = memoria.purge_expired() + memoria.consolidate()
        if removidas:
            b.log_event("memory_maintenance", removed=removidas)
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
        from .relatorio_autonomia import since_last_session

        resumo = since_last_session()
        if resumo:
            print(f"[Betty] Desde a última sessão: {resumo}")
    except Exception as error:
        print(f"[Betty] Resumo da última sessão indisponível: {error}")
    try:
        from .navegacao import activate

        activate()
    except Exception as error:
        print(f"[Betty] Histórico do navegador indisponível: {error}")
    try:
        from .aprendizado import get_learner

        get_learner()
    except Exception as error:
        print(f"[Betty] Aprendizado indisponível: {error}")

    try:
        from .ollama_shutdown import ensure_managed_ollama

        if ensure_managed_ollama():
            print("[Betty] Ollama local iniciado pela Betty; será encerrado apenas pela Betty.")
    except Exception as error:
        print(f"[Betty] Não foi possível verificar ou iniciar o Ollama gerenciado: {error}")


def critical_shutdown(reason: str) -> None:
    """Encerramento pedido pela proteção de recursos."""
    b = app()
    if b._shutdown_in_progress.is_set():
        print(f"[Betty] Encerramento crítico já em andamento: {reason}")
        return
    b._shutdown_full_sync = True
    b._shutdown_in_progress.set()
    print(f"[Betty] Encerramento seguro solicitado: {reason}")
    b.log_event("critical_shutdown", level=40, reason=reason)
    b.shutdown_requested.set()
    b.stop_voice_listener.set()
    try:
        browser_was_open = bool(b.get_current_url())
        b.close_browser()
        if browser_was_open:
            print("[Betty] Sessão Firefox da Betty encerrada para liberar recursos.")
    except Exception as error:
        print(f"[Betty] Falha ao encerrar Firefox exclusivo na proteção crítica: {error}")
    if b._resource_monitor:
        b._resource_monitor.stop()
    if b._autonomy_manager:
        b._autonomy_manager.shutdown()
    try:
        from .sync_service import stop_auto_sync

        stop_auto_sync()
    except Exception as error:
        print(f"[Betty] Não foi possível parar a sincronização automática: {error}")


def start_resource_monitor():
    b = app()
    try:
        from .resource_monitor import ResourceMonitor

        monitor = ResourceMonitor(
            announce=lambda message: (b._notify_discord(f"⚠️ {message}"), b.speak(message)),
            shutdown=critical_shutdown,
        )
        intervalo_atual = getattr(monitor, "check_interval", None)
        if isinstance(intervalo_atual, (int, float)):
            monitor.check_interval = max(
                intervalo_atual,
                features.interval("resource_monitor", intervalo_atual) or 0,
            )
        b._resource_monitor = monitor
        monitor.start()
        if not monitor.available:
            print(f"[Betty] {monitor.error}")
    except Exception as error:
        print(f"[Betty] Não foi possível iniciar a proteção de recursos: {error}")


def start_background_services(battery_available: bool):
    """Sobe cada serviço supervisionado: se cair, reinicia com backoff."""
    import sys

    from .skills.registry import safe_thread

    b = app()
    stop = b.shutdown_requested
    safe_thread(b.facial_check, name="facial-check", stop_event=stop)
    safe_thread(b.monitor, name="monitor", kwargs={"check_battery": battery_available},
                stop_event=stop)
    safe_thread(b.monitor_screen, name="screen-monitor", stop_event=stop)
    safe_thread(b.monitor_mouse_activity, name="input-activity", stop_event=stop)
    if sys.platform.startswith("linux"):
        from .skills.typing.monitor import monitor_typing

        safe_thread(monitor_typing, name="typing", stop_event=stop)
    safe_thread(
        b.monitor_attention,
        name="attention",
        args=(
            betty_busy,
            b.mouse_active_within,
            lambda: (b.session_attention_enabled and features.should_run("attention")
                     and not context_is_quiet()),
        ),
        stop_event=stop,
    )
    if features.should_run("discord"):
        try:
            from .skills.discordia import start_discord

            start_discord(b.executar_comando_remoto)
        except Exception as error:
            print(f"[Betty] Integração com o Discord indisponível: {error}")
    else:
        print(f"[Betty] Discord: {features.get_manager().status('discord')['reason']}.")
    safe_thread(
        b.monitor_reminders,
        name="reminders",
        args=(betty_busy, lambda lembretes: b._announce_reminders(lembretes)),
        kwargs={"interval": int(features.interval("reminders", 15) or 15)},
        stop_event=stop,
    )
    safe_thread(b._monitor_ollama_health, name="ollama-health", stop_event=stop)
    try:
        from .tarefas import get_engine

        engine = get_engine()
        safe_thread(engine.run_forever, name="tasks", args=(stop,), stop_event=stop)
    except Exception as error:
        print(f"[Betty] Motor de tarefas indisponível: {error}")
    try:
        from .monitoramento import get_history

        history = get_history()
        history.on_monitor_change = lambda antes, depois: print(
            f"[Betty] Monitores mudaram: {', '.join(antes) or 'nenhum'} → {', '.join(depois) or 'nenhum'}."
        )
        safe_thread(history.run, name="health-history", args=(stop,), stop_event=stop)
    except Exception as error:
        print(f"[Betty] Histórico de saúde indisponível: {error}")
    def _healthy_snapshot():
        stop.wait(60)  # depois que os serviços estabilizaram
        if not stop.is_set():
            from .diagnostics.snapshot import record_healthy_startup

            record_healthy_startup()

    safe_thread(_healthy_snapshot, name="health-snapshot", stop_event=stop, max_restarts=0)
    start_avatar(stop)
    try:
        from .autonomia_ociosa import enabled as idle_enabled, get_service as idle_service

        if idle_enabled():
            service = idle_service(lambda: b._autonomy_manager)
            safe_thread(service.run, name="idle-autonomy", args=(stop,), stop_event=stop)
    except Exception as error:
        print(f"[Betty] Autonomia por inatividade indisponível: {error}")
    try:
        from .plugins import describe, start_all

        start_all(stop)
        for linha in describe():
            print(f"[Betty Plugins] {linha}")
    except Exception as error:
        print(f"[Betty] Plugins indisponíveis: {error}")


# --- Avatar -----------------------------------------------------------------

def start_avatar(stop) -> None:
    """Serviço do avatar (leve; só abre a janela se estiver ativado e houver tela)."""
    b = app()
    if b.is_android() or stop.is_set():
        return
    try:
        from .avatar.servico import get_service
        from .skills.registry import safe_thread

        service = get_service(providers={
            # processando um comando e ainda não respondendo: rosto "pensando"
            "thinking": lambda: b.task_in_progress.is_set() and not b.is_speaking.is_set(),
            "busy": lambda: bool(b.screen_task_in_progress.is_set()
                                 or features.heavy_task_owner() is not None),
        })
        safe_thread(service.run, name="avatar", args=(stop,), stop_event=stop)
    except Exception as error:
        print(f"[Betty Avatar] Indisponível: {error}")


def avatar_react(kind: str, seconds: float = 1.5) -> None:
    """Reação curta do avatar, se ele estiver rodando (nunca falha)."""
    try:
        from .avatar.servico import active_service

        service = active_service()
        if service is not None:
            service.react(kind, seconds)
    except Exception:
        pass


# --- Encerramento ------------------------------------------------------------

def shutdown_services(*, keyboard_shutdown: bool, text_input_thread=None):
    """Para tudo na ordem segura e devolve se a sincronização final fechou."""
    b = app()
    b.shutdown_requested.set()
    b.stop_voice_listener.set()
    if b._autonomy_manager is not None:
        status = b._autonomy_manager.status()
        if status["enabled"] or status["active"]:
            b._autonomy_manager.shutdown()
    if not b.is_android():
        try:
            from .navegacao import save_session

            if b.get_current_url():
                abas = save_session()
                if abas:
                    print(f"[Betty Browser] Sessão salva ({abas} aba(s)); 'restaura a sessão' reabre.")
        except Exception:
            pass
        try:
            b.close_browser()
        except Exception as error:
            print(f"[Betty Browser] Falha ao encerrar durante shutdown: {error}")
    if b.voice_listener_thread is not None:
        b.voice_listener_thread.join(timeout=1)
    if text_input_thread is not None:
        text_input_thread.join(timeout=0.2)
    if b._resource_monitor:
        b._resource_monitor.stop()
        if b._resource_monitor.thread is not None:
            b._resource_monitor.thread.join(timeout=1)
    b.stop_application_index()
    try:
        from .avatar.servico import active_service

        if active_service() is not None:
            active_service().stop()  # fecha a janela e o processo do renderizador
    except Exception as error:
        print(f"[Betty Avatar] Falha ao encerrar: {error}")
    try:
        from .plugins import stop_all

        stop_all()
    except Exception as error:
        print(f"[Betty] Falha ao encerrar plugins: {error}")
    try:
        from .tarefas import get_engine

        get_engine().suspend_running("Betty encerrada")
    except Exception:
        pass
    try:
        from .sync_service import shutdown_sync

        sync_timeout = max(0.0, float(os.environ.get("BETTY_SYNC_SHUTDOWN_TIMEOUT_SECONDS", "8")))
        if keyboard_shutdown:
            sync_timeout = min(sync_timeout, 2.0)
        sync_closed = shutdown_sync(timeout=sync_timeout, full_sync=b._shutdown_full_sync)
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

        if not shutdown_managed_ollama(timeout=5.0):
            print("[Betty] Não foi possível confirmar o encerramento do Ollama gerenciado.")
    except Exception as error:
        print(f"[Betty] Não foi possível encerrar o Ollama gerenciado: {error}")
    if b._resource_monitor:
        b._resource_monitor.record_shutdown_result(sync_closed)
    try:
        from .diagnostics.snapshot import record_healthy_shutdown

        record_healthy_shutdown()
    except Exception:
        pass
    try:
        from .relatorio_autonomia import mark_session_end

        mark_session_end()
    except Exception:
        pass
    b.log_event("application_stopped", sync_closed=sync_closed)
    return sync_closed
