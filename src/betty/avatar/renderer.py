"""Interface de renderização e o renderizador em processo separado.

``Renderer`` é o contrato que o serviço usa; trocar o PNGTuber por Live2D é
escrever outro backend que fale ``protocolo`` — humor, TTS e comandos não mudam.

``ProcessRenderer`` roda o backend em outro processo:
- uma falha gráfica (ou um erro fatal do X11) não derruba a Betty;
- desativar encerra o processo e devolve toda a memória e os recursos gráficos;
- se a Betty morrer, o stdin do renderizador fecha e ele sai sozinho.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
from collections import deque

from . import protocolo

DEFAULT_BACKEND = "betty.avatar.backend_tk"
GTK_BACKEND = "betty.avatar.backend_gtk"
_SYSTEM_PYTHONS = ("/usr/bin/python3", "/usr/local/bin/python3")
_GTK_PROBE = ("import gi; gi.require_version('Gtk', '3.0'); gi.require_version('GdkPixbuf', '2.0'); "
              "import cairo; from gi.repository import Gtk, GdkPixbuf")
_probe_cache: dict[str, bool] = {}


def _python_has_gtk(python: str, runner=subprocess.run) -> bool:
    if python not in _probe_cache:
        try:
            result = runner([python, "-I", "-c", _GTK_PROBE], capture_output=True, timeout=8)
            _probe_cache[python] = result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            _probe_cache[python] = False
    return _probe_cache[python]


def choose_backend(environ=None, platform: str | None = None, runner=subprocess.run,
                   exists=os.path.exists) -> tuple[str, str]:
    """(módulo, interpretador) do renderizador.

    Linux: GTK3 (transparência real; funciona sob XWayland no COSMIC/GNOME/KDE)
    no próprio Python, se tiver ``gi``, ou no Python do sistema (python3-gi).
    Sem GTK, ou no Windows/macOS: Tk. ``BETTY_AVATAR_BACKEND`` força gtk/tk.
    """
    env = os.environ if environ is None else environ
    platform = platform or sys.platform
    wanted = (env.get("BETTY_AVATAR_BACKEND") or "auto").strip().casefold()
    if wanted == "tk" or platform.startswith("win") or platform == "darwin":
        return DEFAULT_BACKEND, sys.executable
    candidates = [sys.executable] + [p for p in _SYSTEM_PYTHONS if p != sys.executable and exists(p)]
    for python in candidates:
        if _python_has_gtk(python, runner):
            return GTK_BACKEND, python
    return DEFAULT_BACKEND, sys.executable


def _package_root() -> str:
    """Pasta que contém o pacote ``betty`` (para outro interpretador achá-lo)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def display_available(environ=None, platform: str | None = None) -> tuple[bool, str]:
    """Dá para abrir uma janela de desktop aqui? (ok, motivo)."""
    env = os.environ if environ is None else environ
    platform = platform or sys.platform
    try:
        from ..platform import is_android

        android = is_android()
    except Exception:
        android = False
    if android or "ANDROID_ROOT" in env and "TERMUX_VERSION" in env:
        return False, "o avatar visual não está disponível no Android/Termux"
    if platform.startswith("win") or platform == "darwin":
        if importlib.util.find_spec("tkinter") is None:
            return False, "Tkinter não está instalado neste Python"
        return True, ""
    if env.get("DISPLAY"):
        return True, ""
    if env.get("WAYLAND_DISPLAY"):
        return False, "sessão Wayland sem XWayland (o renderizador usa X11/XWayland)"
    return False, "sem ambiente gráfico (DISPLAY vazio)"


class Renderer:
    """Contrato mínimo de um renderizador de avatar."""

    backend = "nenhum"

    def start(self, messages: list[dict]) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def send(self, message: dict) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def stop(self, timeout: float = 2.0) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    @property
    def alive(self) -> bool:  # pragma: no cover - interface
        return False

    pid: int | None = None
    last_error: str = ""


class ProcessRenderer(Renderer):
    def __init__(self, on_event, *, module: str | None = None, popen=subprocess.Popen,
                 python: str | None = None):
        if module is None:
            module, chosen = choose_backend()
            python = python or chosen
        self.on_event = on_event
        self.module = module
        self.popen = popen
        self.python = python or sys.executable
        self.process = None
        self.backend = module.rsplit(".", 1)[-1]
        self.last_error = ""
        self._stderr: deque[str] = deque(maxlen=20)
        self._write_lock = threading.Lock()

    @property
    def pid(self):
        return getattr(self.process, "pid", None)

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, messages: list[dict]) -> bool:
        if self.alive:
            return True
        self.last_error = ""
        try:
            self.process = self.popen(
                [self.python, "-m", self.module],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", bufsize=1,
                env=self._env(),
            )
        except OSError as error:
            self.process = None
            self.last_error = f"não consegui iniciar o renderizador: {error}"
            return False
        for target, name in ((self._read_events, "betty-avatar-eventos"),
                             (self._read_stderr, "betty-avatar-erros")):
            threading.Thread(target=target, name=name, daemon=True).start()
        return all(self.send(message) for message in messages)

    def _env(self) -> dict:
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        if self.python != sys.executable:
            # Python do sistema (GTK): enxerga só o pacote da Betty, não o venv.
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [_package_root(), env.get("PYTHONPATH")]))
            env.pop("VIRTUAL_ENV", None)
            env.pop("PYTHONHOME", None)
        return env

    def send(self, message: dict) -> bool:
        if not self.alive or self.process.stdin is None:
            return False
        try:
            with self._write_lock:
                self.process.stdin.write(protocolo.encode(message))
                self.process.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError) as error:
            self.last_error = f"renderizador parou de responder: {error}"
            return False

    def _read_events(self) -> None:
        process = self.process
        try:
            for line in process.stdout:
                message = protocolo.decode(line)
                if message is not None:
                    try:
                        self.on_event(message)
                    except Exception as error:  # o serviço nunca deve cair por um evento
                        self.last_error = f"evento do renderizador falhou: {error}"
        except (OSError, ValueError):
            pass

    def _read_stderr(self) -> None:
        process = self.process
        try:
            for line in process.stderr:
                line = line.rstrip()
                if line:
                    self._stderr.append(line[:300])
        except (OSError, ValueError):
            pass

    def stderr_tail(self) -> str:
        return " | ".join(list(self._stderr)[-3:])

    def stop(self, timeout: float = 2.0) -> None:
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            self.send({"cmd": "quit"})
            try:
                process.wait(timeout)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout)
        for stream in (process.stdin, process.stdout, process.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        self.process = None
