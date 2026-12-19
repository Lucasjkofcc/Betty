"""Serviço do avatar: liga o estado real da Betty ao renderizador.

- Humor: lê ``betty.humor.get_mood().state`` e é acordado quando ele muda.
- Fala: ganchos de ``skills.tts_state`` (início/fim da reprodução, fila
  esvaziada, erro); a cada ciclo confere ``is_speaking`` para nunca deixar a
  boca "presa" se um aviso se perder. No modo silencioso da Betty nada é
  falado, então a boca não anima.
- Pensando/ocupada: funções passadas por ``servicos`` (sem importar o main).
- Configuração: ``config.json`` é relido quando muda, então ``betty avatar
  ...`` no terminal vale para a Betty em execução.
- Ocultar: janela escondida, renderizador vivo, nenhum timer de animação.
- Desativar: processo encerrado (memória e recursos gráficos liberados) e a
  preferência salva; voz, humor e o resto da Betty continuam.
- Falhas: renderizador que cai é reiniciado com espera; depois de 3 quedas
  seguidas o serviço desiste e mostra o erro no status, sem afetar a Betty.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict

from . import config as cfg
from .estado import Signals, VisualState, parse_expression, visual_state

MAX_RESTARTS = 3
MANUAL_SECONDS = 60


class AvatarService:
    def __init__(self, *, renderer_factory=None, providers: dict | None = None,
                 clock=time.monotonic, display_check=None, features_module=None):
        from .renderer import ProcessRenderer, display_available

        self.renderer_factory = renderer_factory or (lambda on_event: ProcessRenderer(on_event))
        self.display_check = display_check or display_available
        self.providers = providers or {}
        self.clock = clock
        self._features = features_module
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self.renderer = None
        self.config = cfg.load()
        self._config_mtime = cfg.config_mtime()
        self.speaking = False
        self.reaction: tuple[str, float] | None = None
        self.manual: tuple[str, float] | None = None
        self.last_state: VisualState | None = None
        self.renderer_status: dict = {}
        self.backend = ""
        self.last_error = ""
        self.failures = 0
        self.gave_up = False
        self.paused_by_profile = False
        self._next_restart = 0.0
        self._last_status_write = 0.0
        self._listening = False

    # --- integração ---------------------------------------------------------
    def attach(self) -> None:
        """Registra os ganchos de fala e humor (uma vez)."""
        if self._listening:
            return
        self._listening = True
        try:
            from ..skills.tts_state import add_speech_listener

            add_speech_listener(self.on_speech)
        except Exception as error:
            self.last_error = f"sem integração com o TTS: {error}"
        try:
            from ..humor import add_mood_listener

            add_mood_listener(lambda estado: self._wake.set())
        except Exception as error:
            self.last_error = f"sem integração com o humor: {error}"

    def on_speech(self, active: bool) -> None:
        self.speaking = bool(active)
        self._wake.set()

    def _features_mod(self):
        if self._features is None:
            from .. import features

            self._features = features
        return self._features

    # --- sinais -------------------------------------------------------------
    def _call(self, name: str, default):
        provider = self.providers.get(name)
        if provider is None:
            return default
        try:
            return provider()
        except Exception:
            return default

    def _mood(self) -> str:
        if "mood" in self.providers:
            return self._call("mood", "normal")
        try:
            from ..humor import get_mood

            return get_mood().state
        except Exception:
            return "normal"

    def _speaking_now(self) -> bool:
        if "speaking" in self.providers:
            return bool(self._call("speaking", False))
        try:
            from ..skills.tts_state import is_speaking

            return is_speaking.is_set()
        except Exception:
            return False

    def _busy(self) -> bool:
        if "busy" in self.providers:
            return bool(self._call("busy", False))
        try:
            return self._features_mod().heavy_task_owner() is not None
        except Exception:
            return False

    def _sleepy(self) -> bool:
        if "sleepy" in self.providers:
            return bool(self._call("sleepy", False))
        try:
            from ..contexto import user_idle

            hour = time.localtime().tm_hour
            return user_idle(20 * 60) or (1 <= hour < 6 and user_idle(5 * 60))
        except Exception:
            return False

    def signals(self) -> Signals:
        now = self.clock()
        # O gancho do TTS avisa na hora; is_speaking corrige um aviso perdido.
        speaking = self.speaking and self._speaking_now() if self.speaking else False
        if self.speaking and not speaking:
            self.speaking = False
        reaction = self.reaction[0] if self.reaction and self.reaction[1] > now else None
        manual = self.manual[0] if self.manual and self.manual[1] > now else None
        return Signals(mood=self._mood(), speaking=speaking, thinking=bool(self._call("thinking", False)),
                       busy=self._busy(), sleepy=self._sleepy(), reaction=reaction, manual=manual)

    # --- renderizador -------------------------------------------------------
    def wanted_running(self) -> bool:
        return self.config.enabled and not self.gave_up

    def _effective_config(self) -> dict:
        message = self.config.to_message()
        try:
            interval = self._features_mod().interval("avatar")
            if interval:
                message["max_fps"] = max(2, min(self.config.max_fps, int(1 / interval)))
        except Exception:
            pass
        try:
            from .assets import list_sets

            message["available_sets"] = list_sets()
        except Exception:
            pass
        return message

    def _should_show(self) -> bool:
        return self.config.visible and not self.paused_by_profile

    def _start_renderer(self) -> bool:
        ok, reason = self.display_check()
        if not ok:
            self.last_error = reason
            self.gave_up = True  # sem tela: não adianta tentar de novo até reativar
            return False
        self.renderer = self.renderer_factory(self.on_renderer_event)
        self.last_state = visual_state(self.signals())
        messages = [self._effective_config(), self.last_state.to_message()]
        if self._should_show():
            messages.append({"cmd": "show"})
        if not self.renderer.start(messages):
            self.last_error = getattr(self.renderer, "last_error", "") or "o renderizador não iniciou"
            self._renderer_failed()
            return False
        return True

    def _renderer_failed(self) -> None:
        self.failures += 1
        tail = getattr(self.renderer, "stderr_tail", lambda: "")()
        if tail and tail not in self.last_error:
            self.last_error = (self.last_error + " " + tail).strip()[:400]
        if self.renderer is not None:
            try:
                self.renderer.stop(timeout=1)
            except Exception:
                pass
        self.renderer = None
        if self.failures >= MAX_RESTARTS:
            self.gave_up = True
            self._log("avatar_disabled_after_failures", failures=self.failures)
        else:
            self._next_restart = self.clock() + 2 ** self.failures

    def _stop_renderer(self) -> None:
        if self.renderer is not None:
            try:
                self.renderer.stop()
            except Exception:
                pass
        self.renderer = None
        self.renderer_status = {}
        self.backend = ""

    def _send(self, message: dict) -> None:
        if self.renderer is not None and self.renderer.alive:
            self.renderer.send(message)

    def on_renderer_event(self, message: dict) -> None:
        event = message.get("ev")
        if event == "ready":
            self.backend = str(message.get("backend", ""))
            self.failures = 0
            if message.get("problem"):
                self.last_error = str(message["problem"])[:300]
        elif event == "status":
            self.renderer_status = message
        elif event == "moved":
            self.configure(position=f"{int(message['x'])},{int(message['y'])}", echo=False)
        elif event == "set":
            changes = message.get("changes") or {}
            if isinstance(changes, dict):
                try:
                    self.configure(**changes)
                except ValueError as error:
                    self.last_error = str(error)
        elif event == "hide":
            self.hide()
        elif event == "disable":
            threading.Thread(target=self.disable, name="betty-avatar-desativar", daemon=True).start()
        elif event == "error":
            self.last_error = str(message.get("message", ""))[:400]
        self._wake.set()

    # --- comandos (voz, texto, CLI, menu) -----------------------------------
    def _apply_config(self, config: cfg.AvatarConfig, echo: bool = True) -> None:
        with self._lock:
            previous = self.config
            self.config = config
            self._config_mtime = cfg.config_mtime()
            if config.enabled and not previous.enabled:
                self.gave_up = False
                self.failures = 0
            if not config.enabled:
                self._stop_renderer()
                return
            if self.renderer is not None and self.renderer.alive:
                if echo:
                    self._send(self._effective_config())
                if config.visible != previous.visible:
                    self._send({"cmd": "show" if self._should_show() else "hide"})
        self._wake.set()

    def configure(self, echo: bool = True, **changes) -> cfg.AvatarConfig:
        config = cfg.save(**changes)
        self._apply_config(config, echo=echo)
        return config

    def enable(self) -> str:
        ok, reason = self.display_check()
        self.gave_up, self.failures, self._next_restart = False, 0, 0.0  # nova chance
        self.configure(enabled=True, visible=True)
        if not ok:
            return f"Avatar ativado, mas não dá para mostrar aqui: {reason}."
        return "Avatar ativado."

    def disable(self) -> str:
        self.configure(enabled=False)
        return "Avatar desativado. A janela foi fechada e os recursos liberados; o resto da Betty segue normal."

    def show(self) -> str:
        if not self.config.enabled:
            self.enable()
            return "O avatar estava desativado; ativei e mostrei."
        self.configure(visible=True)
        return "Avatar visível."

    def hide(self) -> str:
        self.configure(visible=False)
        return "Avatar oculto (continua pronto; diga 'mostra o avatar' para voltar)."

    def set_quiet(self, quiet: bool) -> str:
        self.configure(quiet=quiet)
        return ("Avatar em modo silencioso: imagem parada, sem piscar nem animar a boca."
                if quiet else "O avatar voltou a animar.")

    def set_manual(self, expression: str | None, seconds: float = MANUAL_SECONDS) -> str | None:
        """Escolhe uma expressão por um tempo; None volta ao automático."""
        if expression is None:
            self.manual = None
            self._wake.set()
            return None
        parsed = parse_expression(expression)
        if parsed is None:
            return None
        self.manual = (parsed, self.clock() + seconds)
        self._wake.set()
        return parsed

    def react(self, kind: str, seconds: float = 1.5) -> None:
        """Reação curta (ex.: surprised ao anunciar um lembrete)."""
        if parse_expression(kind) is None:
            return
        self.reaction = (parse_expression(kind), self.clock() + seconds)
        self._send({"cmd": "react", "kind": kind, "seconds": seconds})
        self._wake.set()

    # --- ciclo --------------------------------------------------------------
    def tick(self) -> None:
        """Um ciclo: configuração externa, perfil, supervisão e estado visual."""
        mtime = cfg.config_mtime()
        if mtime != self._config_mtime:
            self._apply_config(cfg.load())
        try:
            paused = not self._features_mod().should_run("avatar")
        except Exception:
            paused = False
        if paused != self.paused_by_profile:
            self.paused_by_profile = paused
            self._send({"cmd": "show" if self._should_show() else "hide"})
        with self._lock:
            if self.wanted_running():
                if self.renderer is None:
                    if self.clock() >= self._next_restart:
                        self._start_renderer()
                elif not self.renderer.alive:
                    self.last_error = self.last_error or "o renderizador fechou inesperadamente"
                    self._renderer_failed()
            elif self.renderer is not None:
                self._stop_renderer()
            if self.renderer is not None and self.renderer.alive:
                state = visual_state(self.signals())
                if state != self.last_state:
                    self.last_state = state
                    self._send(state.to_message())
        now = self.clock()
        if now - self._last_status_write >= 5:
            self._last_status_write = now
            cfg.write_status(self.status())

    def run(self, stop_event: threading.Event) -> None:
        self.attach()
        if self.config.start == "oculto":
            self.config.visible = False  # só nesta sessão; a preferência salva não muda
        try:
            while not stop_event.is_set():
                try:
                    self.tick()
                except Exception as error:  # o laço do avatar nunca derruba a Betty
                    self.last_error = f"{type(error).__name__}: {error}"[:300]
                timeout = 0.5 if self.speaking or self.reaction or self.manual else 1.0
                if not self.wanted_running():
                    timeout = 3.0
                self._wake.wait(timeout)
                self._wake.clear()
        finally:
            self.stop()

    def stop(self) -> None:
        with self._lock:
            self._stop_renderer()
        cfg.clear_status()

    def status(self) -> dict:
        renderer = self.renderer
        state = self.last_state or VisualState()
        return {
            "ativado": self.config.enabled,
            "visivel": bool(self.config.enabled and self._should_show() and renderer is not None
                            and renderer.alive),
            "oculto_pelo_perfil": self.paused_by_profile,
            "expressao": state.expression,
            "falando": state.talking,
            "humor": state.mood,
            "animacao": ("parada (modo silencioso)" if self.config.quiet
                         else "ligada" if self.config.animations else "só piscar/fala"),
            "renderizador": ("rodando" if renderer is not None and renderer.alive
                             else "desistiu após falhas" if self.gave_up and self.config.enabled
                             else "parado"),
            "backend": self.backend,
            "pid_renderizador": getattr(renderer, "pid", None) if renderer is not None else None,
            "configuracao": asdict(self.config),
            "erro": self.last_error,
        }

    @staticmethod
    def _log(event: str, **fields) -> None:
        try:
            from ..app_logging import log_event

            log_event(event, **fields)
        except Exception:
            pass


_service: AvatarService | None = None
_service_lock = threading.Lock()


def get_service(**kwargs) -> AvatarService:
    global _service
    with _service_lock:
        if _service is None:
            _service = AvatarService(**kwargs)
        return _service


def active_service() -> AvatarService | None:
    """O serviço, se a Betty já o criou (nunca cria)."""
    return _service
