"""Leitura de mouse e teclado direto do kernel (Linux evdev), sem WM/DE.

Lê os dispositivos em ``/dev/input/event*`` em Python puro, sem dependências
compiladas. Funciona em Wayland, X11 e no TTY, independentemente de
compositor (COSMIC, Hyprland, GNOME, KDE...).

Requisito: o usuário precisa ter permissão de leitura nos dispositivos,
normalmente entrando no grupo ``input`` (``sudo usermod -aG input $USER``
e relogar).

Este módulo só publica eventos para quem se inscrever. Ele próprio guarda
apenas o horário da última atividade; nunca registra quais teclas foram
pressionadas.
"""

from __future__ import annotations

import os
import select
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
EV_ABS = 0x03

REL_X = 0x00
REL_Y = 0x01
KEY_A = 30
BTN_LEFT = 0x110
BTN_TOUCH = 0x14A

# struct input_event: timeval (2 x long), type (u16), code (u16), value (s32)
_EVENT_FORMAT = "llHHi"
_EVENT_SIZE = struct.calcsize(_EVENT_FORMAT)

INPUT_DIR = Path("/dev/input")
SYSFS_INPUT = Path("/sys/class/input")
RESCAN_SECONDS = 10.0


@dataclass(frozen=True)
class InputEvent:
    device: str
    kind: str  # "keyboard" ou "pointer"
    type: int
    code: int
    value: int
    timestamp: float


KeyListener = Callable[[InputEvent], None]


def _parse_bitmap(text: str) -> int:
    """Converte o bitmap de capacidades do sysfs (palavras hex, MSB primeiro)."""
    words = text.split()
    if not words:
        return 0
    word_bits = struct.calcsize("l") * 8
    value = 0
    for word in words:
        value = (value << word_bits) | int(word, 16)
    return value


def _has_bit(bitmap: int, bit: int) -> bool:
    return bool(bitmap >> bit & 1)


def classify_device(capabilities: dict[str, str]) -> str | None:
    """Retorna "keyboard", "pointer" ou None a partir das capacidades do sysfs."""
    ev = _parse_bitmap(capabilities.get("ev", "0"))
    key = _parse_bitmap(capabilities.get("key", "0"))
    rel = _parse_bitmap(capabilities.get("rel", "0"))
    if _has_bit(ev, EV_KEY) and _has_bit(key, KEY_A):
        return "keyboard"
    if _has_bit(ev, EV_REL) and _has_bit(rel, REL_X) and _has_bit(rel, REL_Y):
        return "pointer"
    if _has_bit(ev, EV_ABS) and (_has_bit(key, BTN_TOUCH) or _has_bit(key, BTN_LEFT)):
        return "pointer"
    return None


def discover_devices(sysfs: Path = SYSFS_INPUT, devdir: Path = INPUT_DIR) -> dict[str, str]:
    """Mapeia caminho do dispositivo -> tipo, para teclados e dispositivos apontadores."""
    devices: dict[str, str] = {}
    try:
        entries = sorted(sysfs.glob("event*"))
    except OSError:
        return devices
    for entry in entries:
        capabilities = {}
        for name in ("ev", "key", "rel"):
            try:
                capabilities[name] = (entry / "device" / "capabilities" / name).read_text().strip()
            except OSError:
                capabilities[name] = "0"
        kind = classify_device(capabilities)
        if kind is not None:
            devices[str(devdir / entry.name)] = kind
    return devices


def parse_events(data: bytes) -> list[tuple[int, int, int]]:
    events = []
    for offset in range(0, len(data) - _EVENT_SIZE + 1, _EVENT_SIZE):
        _sec, _usec, ev_type, code, value = struct.unpack_from(_EVENT_FORMAT, data, offset)
        events.append((ev_type, code, value))
    return events


class InputActivityReader:
    """Thread única que lê todos os teclados e mouses com ``select``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: list[KeyListener] = []
        self._last_activity: float | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._devices: dict[int, tuple[str, str]] = {}
        self.error: str | None = None

    # -- estado público ---------------------------------------------------
    @property
    def last_activity(self) -> float | None:
        with self._lock:
            return self._last_activity

    def add_listener(self, listener: KeyListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: KeyListener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- ciclo de vida ----------------------------------------------------
    def start(self) -> bool:
        """Abre os dispositivos; retorna False se nenhum puder ser lido."""
        if self.is_running():
            return True
        self._stop.clear()
        if not self._open_devices():
            return False
        self._thread = threading.Thread(target=self._run, name="betty-input", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._close_all()

    # -- internos ---------------------------------------------------------
    def _open_devices(self) -> bool:
        found = discover_devices()
        opened_paths = {path for path, _kind in self._devices.values()}
        denied = []
        for path, kind in found.items():
            if path in opened_paths:
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except PermissionError:
                denied.append(path)
                continue
            except OSError:
                continue
            self._devices[fd] = (path, kind)
        if not self._devices:
            if denied:
                self.error = (
                    "sem permissão para ler /dev/input; adicione seu usuário ao grupo "
                    "'input' (sudo usermod -aG input $USER) e entre de novo na sessão"
                )
            elif not found:
                self.error = "nenhum teclado ou mouse encontrado em /dev/input"
            else:
                self.error = "não foi possível abrir os dispositivos de entrada"
            return False
        self.error = None
        return True

    def _close(self, fd: int) -> None:
        self._devices.pop(fd, None)
        try:
            os.close(fd)
        except OSError:
            pass

    def _close_all(self) -> None:
        for fd in list(self._devices):
            self._close(fd)

    def _dispatch(self, event: InputEvent) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as error:  # um ouvinte quebrado não derruba a leitura
                print(f"[Betty Input] Ouvinte falhou: {type(error).__name__}")

    def _run(self) -> None:
        next_rescan = time.monotonic() + RESCAN_SECONDS
        while not self._stop.is_set():
            if time.monotonic() >= next_rescan:
                self._open_devices()
                next_rescan = time.monotonic() + RESCAN_SECONDS
            fds = list(self._devices)
            if not fds:
                self._stop.wait(1.0)
                continue
            try:
                ready, _, _ = select.select(fds, [], [], 1.0)
            except (OSError, ValueError):
                for fd in fds:
                    try:
                        os.fstat(fd)
                    except OSError:
                        self._close(fd)
                continue
            for fd in ready:
                try:
                    data = os.read(fd, _EVENT_SIZE * 64)
                except BlockingIOError:
                    continue
                except OSError:  # dispositivo desconectado
                    self._close(fd)
                    continue
                path, kind = self._devices.get(fd, ("", ""))
                now = time.time()
                for ev_type, code, value in parse_events(data):
                    if ev_type not in (EV_KEY, EV_REL, EV_ABS):
                        continue
                    with self._lock:
                        self._last_activity = now
                    if ev_type == EV_KEY:
                        self._dispatch(InputEvent(path, kind, ev_type, code, value, now))


_reader: InputActivityReader | None = None
_reader_lock = threading.Lock()


def get_reader() -> InputActivityReader:
    global _reader
    with _reader_lock:
        if _reader is None:
            _reader = InputActivityReader()
        return _reader
