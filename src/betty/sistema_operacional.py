"""Processos, janelas, ambiente gráfico, brilho e notificações (Linux).

Tudo é feito com ferramentas do usuário, sem sudo:
- processos: leitura de ``/proc``;
- janelas: ``hyprctl`` (Hyprland), ``swaymsg`` (Sway) ou ``wmctrl`` (X11/XWayland).
  O COSMIC ainda não oferece uma API pública para outros programas
  controlarem janelas; nele a Betty informa o limite em vez de fingir;
- brilho: ``SetBrightness`` do logind (sessão do próprio usuário) ou ``brightnessctl``;
- notificações: D-Bus ``org.freedesktop.Notifications`` via ``gdbus``.

Fechar processos só atinge processos do próprio usuário, e com SIGTERM
(pedido educado). Nunca SIGKILL automático.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

PROC = Path("/proc")
COMMAND_TIMEOUT = 5


def _run(args, timeout=COMMAND_TIMEOUT) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


# --- Processos ---------------------------------------------------------------

@dataclass
class ProcessInfo:
    pid: int
    name: str
    state: str
    rss_mb: float
    cpu_ticks: int
    uid: int
    cmdline: str = ""


def _clock_ticks():
    try:
        return os.sysconf("SC_CLK_TCK")
    except (ValueError, OSError):
        return 100


def read_process(pid: int, proc: Path = PROC) -> ProcessInfo | None:
    base = proc / str(pid)
    try:
        stat = (base / "stat").read_text()
        status = (base / "status").read_text()
    except OSError:
        return None
    name = stat[stat.find("(") + 1:stat.rfind(")")]
    fields = stat[stat.rfind(")") + 2:].split()
    state = fields[0]
    ticks = int(fields[11]) + int(fields[12])
    rss_kb = 0
    uid = -1
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            rss_kb = int(line.split()[1])
        elif line.startswith("Uid:"):
            uid = int(line.split()[1])
    try:
        cmdline = (base / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        cmdline = ""
    return ProcessInfo(pid, name, state, rss_kb / 1024, ticks, uid, cmdline)


def list_processes(proc: Path = PROC) -> list[ProcessInfo]:
    result = []
    try:
        entries = list(proc.iterdir())
    except OSError:
        return result
    for entry in entries:
        if entry.name.isdigit():
            info = read_process(int(entry.name), proc)
            if info is not None:
                result.append(info)
    return result


def _matches(info: ProcessInfo, name: str) -> bool:
    wanted = name.casefold().strip()
    if not wanted:
        return False
    exe = info.cmdline.split(" ", 1)[0].rsplit("/", 1)[-1].casefold() if info.cmdline else ""
    return wanted in info.name.casefold() or (exe and wanted in exe)


def find_processes(name: str, proc: Path = PROC) -> list[ProcessInfo]:
    return [info for info in list_processes(proc) if _matches(info, name)]


def process_running(name: str, proc: Path = PROC) -> bool:
    return bool(find_processes(name, proc))


def wait_for_process(name: str, timeout: float = 8.0, proc: Path = PROC, sleep=time.sleep) -> bool:
    """Confirma que um programa realmente abriu (aparece em /proc)."""
    deadline = time.monotonic() + timeout
    while True:
        if process_running(name, proc):
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(0.5)


def top_processes(limit: int = 5, interval: float = 0.5, proc: Path = PROC, sleep=time.sleep):
    """Processos que mais consomem CPU (medido num intervalo curto) e RAM."""
    before = {info.pid: info.cpu_ticks for info in list_processes(proc)}
    sleep(interval)
    after = list_processes(proc)
    hz = _clock_ticks()
    rows = []
    for info in after:
        delta = info.cpu_ticks - before.get(info.pid, info.cpu_ticks)
        rows.append((info, 100.0 * delta / hz / max(interval, 1e-6)))
    by_cpu = sorted(rows, key=lambda row: row[1], reverse=True)[:limit]
    by_ram = sorted(after, key=lambda info: info.rss_mb, reverse=True)[:limit]
    return by_cpu, by_ram


def stuck_processes(proc: Path = PROC, *, samples: int = 2, interval: float = 1.0,
                    sleep=time.sleep) -> list[ProcessInfo]:
    """Processos do usuário presos em espera de disco (D) ou zumbis (Z).

    Um app "travado" na interface gráfica nem sempre aparece assim; isso é só
    o que dá para afirmar com segurança pelo kernel.
    """
    uid = os.getuid()
    suspects = {i.pid for i in list_processes(proc) if i.uid == uid and i.state in ("D", "Z")}
    for _ in range(samples - 1):
        if not suspects:
            break
        sleep(interval)
        current = {i.pid for i in list_processes(proc) if i.state in ("D", "Z")}
        suspects &= current
    return [info for pid in suspects if (info := read_process(pid, proc))]


def close_gracefully(name: str, *, timeout: float = 5.0, proc: Path = PROC,
                     kill=os.kill, sleep=time.sleep) -> tuple[int, int]:
    """SIGTERM nos processos do usuário com esse nome; devolve (pedidos, fechados)."""
    uid = os.getuid()
    targets = [info for info in find_processes(name, proc)
               if info.uid == uid and info.pid != os.getpid()]
    for info in targets:
        try:
            kill(info.pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    remaining = targets
    while remaining and time.monotonic() < deadline:
        sleep(0.25)
        remaining = [info for info in remaining if read_process(info.pid, proc) is not None]
    return len(targets), len(targets) - len(remaining)


# --- Ambiente gráfico e janelas ----------------------------------------------

def desktop_environment() -> str:
    """Nome do ambiente gráfico em minúsculas (cosmic, gnome, hyprland, sway...)."""
    for variable in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        value = os.environ.get(variable, "")
        if value:
            return value.split(":")[0].strip().casefold()
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if os.environ.get("SWAYSOCK"):
        return "sway"
    return "desconhecido"


@dataclass
class Window:
    id: str
    title: str
    app: str
    workspace: str = ""
    focused: bool = False


def window_backend() -> str | None:
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        return "hyprctl"
    if os.environ.get("SWAYSOCK") and shutil.which("swaymsg"):
        return "swaymsg"
    if os.environ.get("DISPLAY") and shutil.which("wmctrl"):
        return "wmctrl"
    return None


def _sway_windows(node, workspace=""):
    if node.get("type") == "workspace":
        workspace = str(node.get("name", ""))
    if node.get("pid") and node.get("type") in ("con", "floating_con"):
        yield Window(str(node.get("id")), node.get("name") or "",
                     node.get("app_id") or (node.get("window_properties") or {}).get("class", ""),
                     workspace, bool(node.get("focused")))
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from _sway_windows(child, workspace)


def list_windows() -> list[Window] | None:
    """Janelas abertas, ou None se não há backend neste ambiente."""
    backend = window_backend()
    if backend == "hyprctl":
        raw = _run(["hyprctl", "-j", "clients"])
        active = _run(["hyprctl", "-j", "activewindow"]) or "{}"
        if raw is None:
            return None
        focused = json.loads(active or "{}").get("address")
        return [Window(c.get("address", ""), c.get("title", ""), c.get("class", ""),
                       str((c.get("workspace") or {}).get("name", "")),
                       c.get("address") == focused) for c in json.loads(raw)]
    if backend == "swaymsg":
        raw = _run(["swaymsg", "-t", "get_tree", "-r"])
        return list(_sway_windows(json.loads(raw))) if raw else None
    if backend == "wmctrl":
        raw = _run(["wmctrl", "-lx"])
        if raw is None:
            return None
        active = (_run(["xprop", "-root", "_NET_ACTIVE_WINDOW"]) or "").rsplit(" ", 1)[-1].strip()
        windows = []
        for line in raw.splitlines():
            parts = line.split(None, 4)
            if len(parts) >= 4:
                wid = parts[0]
                windows.append(Window(wid, parts[4] if len(parts) > 4 else "",
                                      parts[2].split(".")[-1], parts[1],
                                      active not in ("", "0x0") and int(wid, 16) == int(active, 16)))
        return windows
    return None


def active_window() -> Window | None:
    for window in list_windows() or []:
        if window.focused:
            return window
    return None


_DIALOG = re.compile(r"(?i)\b(?:salvar|abrir arquivo|confirma\w*|erro|error|aviso|warning|alerta|"
                     r"permiss\w*|autentica\w*|atualiza\w* dispon|save as|open file)\b")


def screen_context(windows: list[Window] | None = None) -> str:
    """Janela ativa e diálogos abertos, em texto, para somar à análise da tela.

    Só nomes de app e títulos; vazio se não houver backend de janelas (COSMIC).
    """
    windows = list_windows() if windows is None else windows
    if not windows:
        return ""
    partes = []
    ativa = next((w for w in windows if w.focused), None)
    if ativa:
        partes.append(f"Janela ativa: {ativa.app} — {ativa.title[:120]}")
    dialogos = [w for w in windows if _DIALOG.search(w.title or "")]
    if dialogos:
        partes.append("Diálogos abertos: " + "; ".join(f"{w.app}: {w.title[:80]}" for w in dialogos[:3]))
    partes.append(f"{len(windows)} janela(s) aberta(s)")
    return ". ".join(partes)


def _find_window(query: str) -> Window | None:
    query = query.casefold()
    for window in list_windows() or []:
        if query in window.title.casefold() or query in window.app.casefold():
            return window
    return None


_WINDOW_ACTIONS = {
    "hyprctl": {
        "focar": lambda w: ["hyprctl", "dispatch", "focuswindow", f"address:{w.id}"],
        "maximizar": lambda w: ["hyprctl", "dispatch", "fullscreen", "1"],
        "fechar": lambda w: ["hyprctl", "dispatch", "closewindow", f"address:{w.id}"],
    },
    "swaymsg": {
        "focar": lambda w: ["swaymsg", f"[con_id={w.id}]", "focus"],
        "maximizar": lambda w: ["swaymsg", f"[con_id={w.id}]", "fullscreen", "toggle"],
        "minimizar": lambda w: ["swaymsg", f"[con_id={w.id}]", "move", "scratchpad"],
        "fechar": lambda w: ["swaymsg", f"[con_id={w.id}]", "kill"],
    },
    "wmctrl": {
        "focar": lambda w: ["wmctrl", "-ia", w.id],
        "maximizar": lambda w: ["wmctrl", "-ir", w.id, "-b", "add,maximized_vert,maximized_horz"],
        "restaurar": lambda w: ["wmctrl", "-ir", w.id, "-b", "remove,maximized_vert,maximized_horz"],
        "minimizar": lambda w: ["xdotool", "windowminimize", str(int(w.id, 16))],
        "fechar": lambda w: ["wmctrl", "-ic", w.id],
    },
}


def window_action(action: str, query: str) -> str:
    backend = window_backend()
    if backend is None:
        return no_window_backend_message()
    window = _find_window(query)
    if window is None:
        return f"Não encontrei uma janela com '{query}'."
    build = _WINDOW_ACTIONS.get(backend, {}).get(action)
    if build is None:
        return f"Não sei {action} janelas neste ambiente ({backend})."
    if action == "maximizar" and backend == "hyprctl":
        _run(_WINDOW_ACTIONS["hyprctl"]["focar"](window))
    return (f"Feito: {action} {window.app or window.title}."
            if _run(build(window)) is not None else f"Não consegui {action} a janela.")


def no_window_backend_message() -> str:
    de = desktop_environment()
    if de == "cosmic":
        return ("No COSMIC ainda não há uma interface pública para outro programa controlar "
                "janelas. Consigo abrir e fechar programas, mas não mover ou maximizar janelas.")
    return (f"Não encontrei como controlar janelas em {de}. "
            "Funciona com Hyprland, Sway ou X11 com wmctrl instalado.")


def workspaces() -> list[str] | None:
    backend = window_backend()
    if backend == "hyprctl":
        raw = _run(["hyprctl", "-j", "workspaces"])
        return [str(w.get("name")) for w in json.loads(raw)] if raw else None
    if backend == "swaymsg":
        raw = _run(["swaymsg", "-t", "get_workspaces", "-r"])
        return [str(w.get("name")) for w in json.loads(raw)] if raw else None
    if backend == "wmctrl":
        raw = _run(["wmctrl", "-d"])
        return [line.split(None, 9)[-1] for line in raw.splitlines()] if raw else None
    return None


def monitors(drm: Path = Path("/sys/class/drm")) -> list[str]:
    """Saídas de vídeo conectadas, lidas do kernel (funciona em qualquer DE)."""
    connected = []
    try:
        for status in sorted(drm.glob("card*-*/status")):
            if status.read_text().strip() == "connected":
                connected.append(status.parent.name.split("-", 1)[1])
    except OSError:
        pass
    return connected


# --- Brilho ------------------------------------------------------------------

BACKLIGHT = Path("/sys/class/backlight")


def _backlight_device(base: Path = BACKLIGHT) -> Path | None:
    try:
        devices = sorted(base.iterdir())
    except OSError:
        return None
    return devices[0] if devices else None


def brightness_percent(base: Path = BACKLIGHT) -> int | None:
    device = _backlight_device(base)
    if device is None:
        return None
    try:
        current = int((device / "brightness").read_text())
        maximum = int((device / "max_brightness").read_text())
    except (OSError, ValueError):
        return None
    return round(100 * current / maximum) if maximum else None


def set_brightness(percent: int, base: Path = BACKLIGHT) -> str:
    device = _backlight_device(base)
    if device is None:
        return "Não encontrei controle de brilho (normal em monitores externos de desktop)."
    percent = max(5, min(100, int(percent)))  # nunca apagar a tela por completo
    try:
        maximum = int((device / "max_brightness").read_text())
    except (OSError, ValueError):
        return "Não consegui ler o brilho máximo."
    value = round(maximum * percent / 100)
    ok = _run([
        "gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
        "--object-path", "/org/freedesktop/login1/session/auto",
        "--method", "org.freedesktop.login1.Session.SetBrightness",
        "backlight", device.name, str(value),
    ]) is not None
    if not ok and shutil.which("brightnessctl"):
        ok = _run(["brightnessctl", "set", f"{percent}%"]) is not None
    return f"Brilho em {percent}%." if ok else "Não consegui ajustar o brilho."


# --- Notificações ------------------------------------------------------------

def notify(title: str, body: str, *, urgency: int = 1) -> bool:
    """Notificação do ambiente gráfico (D-Bus); False se não houver servidor."""
    title, body = str(title)[:120], str(body)[:500]
    if shutil.which("gdbus"):
        hints = f"{{'urgency': <byte {int(urgency)}>}}"
        if _run([
            "gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
            "--object-path", "/org/freedesktop/Notifications",
            "--method", "org.freedesktop.Notifications.Notify",
            "Betty", "0", "", title, body, "[]", hints, "8000",
        ]) is not None:
            return True
    if shutil.which("notify-send"):
        return _run(["notify-send", "-a", "Betty", title, body]) is not None
    return False
