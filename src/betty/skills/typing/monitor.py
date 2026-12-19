"""Monitor de digitação: corrige o que você escreve e sugere coisas.

Funciona sem AT-SPI e sem WM: lê o teclado pelo evdev (``input_activity``),
reconstrói o trecho atual e, quando você para de digitar, manda a frase para
o LanguageTool local.

Privacidade (o que o código garante e o que NÃO garante):
- desligado por padrão (``BETTY_TYPING_MONITOR=1`` ou o perfil ``completa`` liga);
- o texto não é gravado pela Betty: nada vai para disco, log, memória,
  Supabase ou Discord; só existe na RAM do processo enquanto é analisado;
- limites honestos: em Python não é possível zerar cópias de strings, então
  trechos podem permanecer na RAM até o coletor de lixo liberar (e, como
  qualquer RAM, ir para o swap ou um core dump); a notificação de correção
  mostra a palavra errada e o servidor de notificações do ambiente gráfico pode
  guardá-la no histórico; o LanguageTool local recebe a frase (não guarda por
  padrão, mas pode registrar se for configurado com log detalhado);
- a quarentena de senhas é uma heurística, NÃO uma garantia: senhas feitas de
  palavras comuns separadas por espaço passam por ela. Em contextos sensíveis,
  pause o monitor ("Betty, para de olhar") ou use BETTY_TYPING_BLOCKED_APPS;
- todo trecho começa em quarentena e só é analisado quando deixa de parecer
  senha (``password.looks_like_password``); se você apertar Enter, Tab ou
  clicar enquanto ainda parece senha, o trecho é apagado sem ser analisado;
- depois de um e-mail/usuário seguido de Tab, o campo seguinte é tratado como
  senha até Enter ou clique;
- pausa automática com tela bloqueada, processos de senha (pinentry, polkit,
  sudo, ssh, gerenciadores de senha) ou apps bloqueados
  (``BETTY_TYPING_BLOCKED_APPS``), por comando ("Betty, para de olhar") ou
  pelo gerenciador de funcionalidades (``betty skills pausar typing_monitor``);
- o texto digitado nunca vira comando: este módulo não chama o roteador de
  comandos da Betty, só o LanguageTool e, opcionalmente, sugestões do Qwen;
- economia: nada é enviado tecla a tecla; a análise só acontece depois de uma
  pausa na digitação, e sem digitação recente o laço acorda 1x/s e não verifica
  processos nem chama ``loginctl``.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .buffer import TypingBuffer
from .keymap import KeyTranslator, detect_layout
from .languagetool import Correction, find_corrections
from .password import (
    load_dictionary,
    looks_like_login_identifier,
    looks_like_password,
)

EV_KEY = 0x01
POINTER_BUTTONS = range(0x110, 0x118)

DEBOUNCE_SECONDS = 1.5
PAUSE_CHECK_SECONDS = 3.0
TYPING_RECENT_SECONDS = 10.0  # só verifica contexto sensível se houve digitação recente
SENSITIVE_RECHECK_SECONDS = 1.0  # revalida logo antes de analisar
MIN_CHECK_LENGTH = 8
SUGGESTION_INTERVAL = 15 * 60
SUGGESTION_MIN_LENGTH = 60

SENSITIVE_PROCESSES = frozenset(
    {
        "pinentry", "pinentry-gnome3", "pinentry-qt", "pinentry-gtk-2", "pinentry-curses",
        "pinentry-tty", "polkit-agent-he", "gcr-prompter", "ksshaskpass", "ssh-askpass",
        "sudo", "su", "doas", "passwd", "ssh", "keepassxc", "bitwarden", "1password",
        "enpass", "kwalletmanager5", "seahorse",
    }
)


def running_process_names(proc: Path = Path("/proc")) -> set[str]:
    names = set()
    try:
        entries = list(proc.iterdir())
    except OSError:
        return names
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            names.add((entry / "comm").read_text().strip())
        except OSError:
            continue
    return names


def session_locked() -> bool:
    session = os.environ.get("XDG_SESSION_ID") or "auto"
    try:
        output = subprocess.run(
            ["loginctl", "show-session", session, "-p", "LockedHint"],
            capture_output=True, text=True, timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "LockedHint=yes" in output


def blocked_apps() -> frozenset[str]:
    """Apps bloqueados pelo usuário (BETTY_TYPING_BLOCKED_APPS=app1,app2)."""
    configured = os.environ.get("BETTY_TYPING_BLOCKED_APPS", "")
    return frozenset(item.strip()[:15] for item in configured.split(",") if item.strip())


def sensitive_context() -> str | None:
    """Motivo para pausar, ou None."""
    names = running_process_names()
    if names & SENSITIVE_PROCESSES:
        return "programa de senha aberto"
    if names & blocked_apps():
        return "aplicativo bloqueado aberto"
    if session_locked():
        return "tela bloqueada"
    return None


def send_notification(title: str, body: str) -> bool:
    """Notificação pelo D-Bus padrão (funciona em qualquer DE com servidor de notificações)."""
    try:
        result = subprocess.run(
            [
                "gdbus", "call", "--session",
                "--dest", "org.freedesktop.Notifications",
                "--object-path", "/org/freedesktop/Notifications",
                "--method", "org.freedesktop.Notifications.Notify",
                "Betty", "0", "accessories-text-editor", title, body,
                "[]", "{}", "8000",
            ],
            capture_output=True, timeout=3,
        )
        if result.returncode == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        return subprocess.run(
            ["notify-send", "-a", "Betty", title, body], capture_output=True, timeout=3
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@dataclass
class _Segment:
    buffer: TypingBuffer
    last_change: float = 0.0
    checked_text: str | None = None
    forced_quarantine: bool = False


class TypingMonitor:
    def __init__(
        self,
        *,
        layout: str | None = None,
        checker: Callable[[str], list[Correction]] = find_corrections,
        notifier: Callable[[str, str], bool] = send_notification,
        sensitive: Callable[[], str | None] = sensitive_context,
        suggester: Callable[[str], str | None] | None = None,
        dictionary: frozenset[str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.translator = KeyTranslator(layout or detect_layout())
        self.checker = checker
        self.notifier = notifier
        self.sensitive = sensitive
        self.suggester = suggester
        self.dictionary = dictionary
        self.clock = clock
        self._lock = threading.Lock()
        self._segment = _Segment(TypingBuffer())
        self._login_flow = False
        self._paused_reason: str | None = None
        self._user_paused = False
        self.suggestion_interval = SUGGESTION_INTERVAL
        self._last_suggestion = -SUGGESTION_INTERVAL
        self._last_error: str | None = None
        self._stop = threading.Event()
        self._last_key = -1e9
        self._last_sensitive_check = -1e9
        self._manager_paused: str | None = None

    # -- controle ---------------------------------------------------------
    def pause(self) -> None:
        with self._lock:
            self._user_paused = True
            self._discard()

    def resume(self) -> None:
        with self._lock:
            self._user_paused = False

    @property
    def paused(self) -> bool:
        return (
            self._user_paused
            or self._paused_reason is not None
            or self._manager_paused is not None
        )

    def pause_reason(self) -> str | None:
        if self._user_paused:
            return "pausado pelo usuário"
        return self._paused_reason or self._manager_paused

    def stop(self) -> None:
        self._stop.set()

    # -- eventos (chamado pela thread de entrada; precisa ser rápido) ------
    def on_input(self, event) -> None:
        if event.type != EV_KEY:
            return
        with self._lock:
            if self.paused:
                return
            if event.kind == "pointer" or event.code in POINTER_BUTTONS:
                if event.value == 1:
                    self._end_segment(reason="click")
                return
            self._last_key = self.clock()
            action = self.translator.feed(event.code, event.value)
            if action.kind == "none":
                return
            if action.kind in ("submit", "field_change", "focus_change"):
                self._end_segment(reason=action.kind)
                return
            segment = self._segment
            segment.buffer.apply(action)
            segment.last_change = self.clock()
            if segment.buffer.uncertain:
                # Editando texto que não vimos: o trecho não é confiável.
                self._discard()

    # -- lógica de segmentos (com _lock) ----------------------------------
    def _discard(self) -> None:
        forced = self._segment.forced_quarantine
        self._segment.buffer.wipe()
        self._segment = _Segment(TypingBuffer(), forced_quarantine=forced)
        self.translator.reset()

    def _quarantined(self, text: str) -> bool:
        return self._segment.forced_quarantine or looks_like_password(text, self.dictionary)

    def _end_segment(self, *, reason: str) -> None:
        text = self._segment.buffer.text
        pending = None
        if text and not self._quarantined(text) and text != self._segment.checked_text:
            pending = text  # analisa a frase enviada mesmo depois do Enter
        is_login_id = reason == "field_change" and looks_like_login_identifier(text)
        self._segment.buffer.wipe()
        self._segment = _Segment(TypingBuffer())
        self.translator.reset()
        if reason in ("submit", "click", "focus_change"):
            self._login_flow = False
        if is_login_id:
            self._login_flow = True
        self._segment.forced_quarantine = self._login_flow
        if pending:
            threading.Thread(target=self._analyze, args=(pending,), daemon=True).start()

    def _ready_text(self) -> str | None:
        segment = self._segment
        text = segment.buffer.text
        if (
            len(text.strip()) < MIN_CHECK_LENGTH
            or text == segment.checked_text
            or self.clock() - segment.last_change < DEBOUNCE_SECONDS
            or self._quarantined(text)
        ):
            return None
        segment.checked_text = text
        return text

    # -- análise ----------------------------------------------------------
    def _analyze(self, text: str) -> None:
        try:
            corrections = self.checker(text)
        except (ConnectionError, ValueError, OSError) as error:
            message = str(error)
            if message != self._last_error:
                print(f"[Betty Digitação] {message}")
                self._last_error = message
            return
        self._last_error = None
        if corrections:
            correction = corrections[-1]
            if not self.notifier("Betty — correção", correction.comment):
                # Sem servidor de notificação: não imprime o trecho digitado no
                # terminal (a saída pode estar sendo gravada em arquivo).
                print("[Betty] Encontrei um possível erro no que você digitou, "
                      "mas não há servidor de notificações para mostrar.")
            return
        self._maybe_suggest(text)

    def _maybe_suggest(self, text: str) -> None:
        if self.suggester is None or len(text) < SUGGESTION_MIN_LENGTH:
            return
        now = self.clock()
        if now - self._last_suggestion < self.suggestion_interval:
            return
        from ...features import heavy_task, memory_pressure

        if memory_pressure():
            return
        with heavy_task("typing-suggestion") as livre:
            if not livre:
                return  # Ollama/visão/navegador ocupados: não empilha outra tarefa pesada
            self._last_suggestion = now
            self._suggest(text)

    def _suggest(self, text: str) -> None:
        try:
            suggestion = self.suggester(text)
        except Exception as error:
            print(f"[Betty Digitação] Sugestão indisponível: {type(error).__name__}")
            return
        if suggestion:
            self.notifier("Betty — sugestão", suggestion)

    def _check_sensitive(self) -> None:
        reason = self.sensitive()
        self._last_sensitive_check = self.clock()
        with self._lock:
            if reason and not self._paused_reason:
                self._discard()
            self._paused_reason = reason

    def tick(self) -> None:
        """Um passo do laço de análise (separado para testes)."""
        with self._lock:
            text = None if self.paused else self._ready_text()
        if not text:
            return
        if self.clock() - self._last_sensitive_check > SENSITIVE_RECHECK_SECONDS:
            # Nunca analisa sem confirmar, agora, que não há contexto de senha.
            self._check_sensitive()
            if self.paused:
                return
        self._analyze(text)

    def run(self, reader, *, manager_check=None) -> None:
        """Laço de fundo. Sem digitação recente, quase não faz nada."""
        reader.add_listener(self.on_input)
        next_pause_check = 0.0
        next_manager_check = 0.0
        try:
            while not self._stop.is_set():
                now = self.clock()
                if manager_check is not None and now >= next_manager_check:
                    reason = manager_check()
                    with self._lock:
                        if reason and not self._manager_paused:
                            self._discard()
                        self._manager_paused = reason
                    next_manager_check = now + 5.0
                typing_recently = now - self._last_key <= TYPING_RECENT_SECONDS
                if typing_recently and now >= next_pause_check:
                    self._check_sensitive()
                    next_pause_check = now + PAUSE_CHECK_SECONDS
                self.tick()
                # Ocioso: acorda menos. Digitando: 0,3 s para o debounce.
                self._stop.wait(0.3 if typing_recently else 1.0)
        finally:
            reader.remove_listener(self.on_input)
            with self._lock:
                self._discard()


_monitor: TypingMonitor | None = None


def get_monitor() -> TypingMonitor | None:
    return _monitor


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "sim", "yes"}


def typing_monitor_enabled() -> bool:
    """Liga por BETTY_TYPING_MONITOR=1 ou por um perfil que o inclua (ex.: completa)."""
    if _env_flag("BETTY_TYPING_MONITOR"):
        return True
    try:
        from ...features import get_manager

        manager = get_manager()
        return manager.effective_profile() != "padrao" and manager.configured_enabled("typing_monitor")
    except Exception:
        return False


def typing_suggestions_enabled() -> bool:
    if _env_flag("BETTY_TYPING_SUGGESTIONS"):
        return True
    try:
        from ...features import get_manager

        manager = get_manager()
        return manager.effective_profile() != "padrao" and manager.configured_enabled("typing_suggestions")
    except Exception:
        return False


def _manager_pause_reason() -> str | None:
    try:
        from ...features import get_manager

        manager = get_manager()
        if not manager.configured_enabled("typing_monitor") and not _env_flag("BETTY_TYPING_MONITOR"):
            return "desativado no perfil"
        return manager.pause_reason("typing_monitor")
    except Exception:
        return None


def _qwen_suggester(text: str) -> str | None:
    from ...qwen import sugerir_durante_digitacao

    return sugerir_durante_digitacao(text)


def monitor_typing() -> None:
    """Ponto de entrada da thread de fundo."""
    global _monitor
    if not typing_monitor_enabled():
        print("[Betty] Monitor de digitação desligado (BETTY_TYPING_MONITOR=1 liga).")
        return
    from ..input_activity import get_reader

    reader = get_reader()
    if not reader.start():
        print(f"[Betty] Monitor de digitação indisponível: {reader.error}")
        return
    suggestions = typing_suggestions_enabled()
    dictionary = load_dictionary()
    _monitor = TypingMonitor(
        suggester=_qwen_suggester if suggestions else None,
        dictionary=dictionary,
    )
    print(
        "[Betty] Monitor de digitação ativo "
        f"(layout {_monitor.translator.layout}, "
        f"dicionário {'pt-BR' if dictionary else 'básico'})."
    )
    try:
        from ...features import interval

        _monitor.suggestion_interval = interval("typing_suggestions", SUGGESTION_INTERVAL) or SUGGESTION_INTERVAL
    except Exception:
        pass
    _monitor.run(reader, manager_check=_manager_pause_reason)
