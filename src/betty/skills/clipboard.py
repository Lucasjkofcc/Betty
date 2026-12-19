"""Área de transferência (clipboard): copiar, ler e colar.

Backends, na ordem em que são tentados:
- Wayland: ``wl-copy`` / ``wl-paste`` (pacote ``wl-clipboard``);
- X11/XWayland: ``xclip`` ou ``xsel``;
- Windows: PowerShell (``Set-Clipboard`` / ``Get-Clipboard``);
- macOS: ``pbcopy`` / ``pbpaste``; Android/Termux: ``termux-clipboard-*``.

"Colar aqui" simula Ctrl+V na janela em foco com ``wtype`` (Wayland),
``ydotool`` ou ``xdotool`` (X11), ou SendKeys no Windows. Sem nenhum deles,
o texto fica copiado e a Betty avisa para colar com Ctrl+V.

Privacidade: o conteúdo da área de transferência pode ter senhas. Ele só é
lido quando o usuário pede, nunca vai para log, memória, Discord ou Supabase,
e é tratado como dado (nunca como comando).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

MAX_CLIPBOARD = 100_000
TIMEOUT = 5


class ClipboardError(RuntimeError):
    pass


def _wayland(env=None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("WAYLAND_DISPLAY"))


def _x11(env=None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("DISPLAY"))


def copy_commands(env=None, platform=None, which=shutil.which) -> list[list[str]]:
    platform = platform or sys.platform
    commands = []
    if platform.startswith("win"):
        return [["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"], ["clip"]]
    if platform == "darwin":
        return [["pbcopy"]]
    if which("termux-clipboard-set"):
        commands.append(["termux-clipboard-set"])
    if _wayland(env) and which("wl-copy"):
        commands.append(["wl-copy"])
    if _x11(env):
        if which("xclip"):
            commands.append(["xclip", "-selection", "clipboard", "-in"])
        if which("xsel"):
            commands.append(["xsel", "--clipboard", "--input"])
    return commands


def paste_commands(env=None, platform=None, which=shutil.which) -> list[list[str]]:
    platform = platform or sys.platform
    commands = []
    if platform.startswith("win"):
        return [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]
    if platform == "darwin":
        return [["pbpaste"]]
    if which("termux-clipboard-get"):
        commands.append(["termux-clipboard-get"])
    if _wayland(env) and which("wl-paste"):
        commands.append(["wl-paste", "--no-newline"])
    if _x11(env):
        if which("xclip"):
            commands.append(["xclip", "-selection", "clipboard", "-out"])
        if which("xsel"):
            commands.append(["xsel", "--clipboard", "--output"])
    return commands


def backend(env=None, platform=None, which=shutil.which) -> str | None:
    commands = copy_commands(env, platform, which)
    return commands[0][0] if commands else None


def missing_hint(env=None, platform=None) -> str:
    platform = platform or sys.platform
    if platform.startswith(("win", "darwin")):
        return ""
    if _wayland(env):
        return "instale o wl-clipboard (ex.: 'instala o pacote wl-clipboard')"
    return "instale o xclip ou o xsel"


def copy(text: str, *, run=subprocess.run, env=None, platform=None, which=shutil.which) -> str:
    """Copia o texto; devolve o nome da ferramenta usada."""
    text = str(text)[:MAX_CLIPBOARD]
    commands = copy_commands(env, platform, which)
    if not commands:
        raise ClipboardError(f"nenhuma ferramenta de área de transferência; {missing_hint(env, platform)}")
    errors = []
    for command in commands:
        try:
            # wl-copy/xclip/xsel ficam em segundo plano servindo o conteúdo:
            # não esperar a saída deles (stdout/stderr descartados).
            run(command, input=text, text=True, timeout=TIMEOUT, check=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return command[0]
        except (OSError, subprocess.SubprocessError) as error:
            errors.append(f"{command[0]}: {type(error).__name__}")
    raise ClipboardError("não consegui copiar (" + "; ".join(errors) + ")")


def paste(*, run=subprocess.run, env=None, platform=None, which=shutil.which) -> str:
    """Conteúdo de texto da área de transferência ("" se vazia)."""
    commands = paste_commands(env, platform, which)
    if not commands:
        raise ClipboardError(f"nenhuma ferramenta de área de transferência; {missing_hint(env, platform)}")
    errors = []
    for command in commands:
        try:
            result = run(command, capture_output=True, text=True, timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError) as error:
            errors.append(f"{command[0]}: {type(error).__name__}")
            continue
        if result.returncode == 0:
            return (result.stdout or "")[:MAX_CLIPBOARD]
        # wl-paste sai com erro quando a área está vazia ou não tem texto
        if "nothing" in (result.stderr or "").casefold() or "no selection" in (result.stderr or "").casefold():
            return ""
        errors.append(f"{command[0]}: saída {result.returncode}")
    raise ClipboardError("não consegui ler (" + "; ".join(errors) + ")")


def paste_key_command(env=None, platform=None, which=shutil.which) -> list[str] | None:
    """Comando que aperta Ctrl+V na janela em foco, se houver ferramenta."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        return ["powershell", "-NoProfile", "-Command",
                "(New-Object -ComObject WScript.Shell).SendKeys('^v')"]
    if platform == "darwin":
        return ["osascript", "-e", 'tell application "System Events" to keystroke "v" using command down']
    if _wayland(env) and which("wtype"):
        return ["wtype", "-M", "ctrl", "v", "-m", "ctrl"]
    if which("ydotool"):
        return ["ydotool", "key", "29:1", "47:1", "47:0", "29:0"]
    if _x11(env) and not _wayland(env) and which("xdotool"):
        return ["xdotool", "key", "--clearmodifiers", "ctrl+v"]
    return None


def paste_into_focus(*, run=subprocess.run, env=None, platform=None, which=shutil.which) -> bool:
    command = paste_key_command(env, platform, which)
    if command is None:
        return False
    try:
        run(command, timeout=TIMEOUT, check=True, capture_output=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def single_line(text: str, limit: int = 500) -> str:
    """Texto seguro para colar sozinho: uma linha, sem caracteres de controle.

    Usado quando o conteúdo veio da web e vai ser colado automaticamente:
    uma quebra de linha num terminal em foco viraria Enter.
    """
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text))
    return " ".join(text.split())[:limit]
