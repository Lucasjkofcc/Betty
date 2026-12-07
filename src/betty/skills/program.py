import os
import re
import shutil
import sqlite3
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

from .application_index import (
    Application,
    get_application_index,
)


WHATSAPP_URL = "https://web.whatsapp.com"
STEAM_GAMES = {
    "ddlc": "698780",
}

# Sites que normalmente representam contas pessoais. Eles são abertos pelo
# Firefox encontrado no índice de aplicativos, sem o perfil isolado da Betty.
PERSONAL_SITE_URLS = {
    "amazon": "https://www.amazon.com.br",
    "chatgpt": "https://chatgpt.com",
    "discord": "https://discord.com/app",
    "facebook": "https://www.facebook.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "mercado livre": "https://www.mercadolivre.com.br",
    "netflix": "https://www.netflix.com",
    "reddit": "https://www.reddit.com",
    "spotify": "https://open.spotify.com",
    "steam": "https://store.steampowered.com",
    "tiktok": "https://www.tiktok.com",
    "twitch": "https://www.twitch.tv",
    "whatsapp": WHATSAPP_URL,
    "x": "https://x.com",
    "youtube": "https://www.youtube.com",
}


def _normalize_personal_site(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return "https://www.google.com"
    known_url = PERSONAL_SITE_URLS.get(value.casefold())
    if known_url:
        return known_url
    if value.casefold().startswith(("http://", "https://")):
        return value
    if "." in value and " " not in value:
        return f"https://{value}"
    return f"https://www.google.com/search?q={quote_plus(value)}"


def _application_is_available(application: Application) -> bool:
    if application.launch_kind in {
        "shortcut",
        "windows-script",
        "mac-application",
    }:
        return Path(application.command[0]).exists()
    if application.launch_kind == "windows-store":
        return True

    executable = application.command[0]
    if os.path.isabs(executable):
        return Path(executable).is_file()
    return shutil.which(executable) is not None


def _launch_application(application: Application, arguments: list[str]) -> None:
    if application.launch_kind in {"shortcut", "windows-script"}:
        if arguments:
            raise ValueError("This application shortcut does not accept arguments.")
        getattr(os, "startfile")(application.command[0])
        return

    if application.launch_kind == "windows-store":
        explorer = shutil.which("explorer.exe") or "explorer.exe"
        subprocess.Popen(
            [explorer, f"shell:AppsFolder\\{application.command[0]}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    if application.launch_kind == "mac-application":
        subprocess.Popen(
            ["open", "-a", application.command[0], *arguments],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    subprocess.Popen(
        [*application.command, *arguments],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _open_whatsapp_web() -> str:
    try:
        if not webbrowser.open(WHATSAPP_URL, new=2):
            return "Não consegui abrir o WhatsApp Web no navegador padrão."
    except (OSError, webbrowser.Error) as error:
        return f"Erro ao abrir o WhatsApp Web: {error}"
    return "Abrindo o WhatsApp Web no navegador padrão."


def open_program(program: str) -> str:
    program = program.strip()
    if program.casefold() == "whatsapp":
        return _open_whatsapp_web()

    try:
        index = get_application_index()
        applications = index.search(program)
        if not applications:
            applications = index.discover_targeted(program)
        if not applications:
            return f"Não encontrei o aplicativo {program} instalado."

        application = applications[0]
        if not _application_is_available(application):
            index.remove(application.app_id)
            applications = index.discover_targeted(program)
            if not applications:
                return f"Não encontrei o aplicativo {program} instalado."
            application = applications[0]
            if not _application_is_available(application):
                index.remove(application.app_id)
                return f"Não encontrei o aplicativo {program} instalado."

        _launch_application(application, [])
        return f"Abrindo {program}. eu diria"
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        return f"Erro ao abrir o programa {program}: {error}"


def _application_process_names(application: Application) -> list[str]:
    names = []
    seen = set()
    generic_launchers = {
        "cmd",
        "env",
        "explorer",
        "flatpak",
        "java",
        "python",
        "python3",
        "sh",
        "snap",
    }

    if application.launch_kind not in {
        "shortcut",
        "windows-store",
        "mac-application",
    }:
        executable = Path(application.command[0])
        executable_name = (
            executable.stem if executable.suffix else executable.name
        )
        if executable_name.casefold() not in generic_launchers:
            names.append(executable_name)

    names.extend((application.name, *application.aliases))
    process_names = []
    for candidate in names:
        candidate_path = Path(candidate)
        name = (
            candidate_path.stem
            if candidate_path.suffix.casefold() in {".exe", ".com"}
            else candidate_path.name
        )
        if (
            name
            and name.casefold() not in generic_launchers
            and re.fullmatch(r"[\w .-]+", name)
            and name.casefold() not in seen
        ):
            process_names.append(name)
            seen.add(name.casefold())
    return process_names


def _request_application_close(application: Application) -> bool:
    if application.platform == "windows":
        powershell = shutil.which("powershell.exe") or "powershell.exe"
        names = _application_process_names(application)
        if not names:
            return False
        powershell_names = ", ".join(
            "'" + name.replace("'", "''") + "'" for name in names
        )
        script = (
            f"$names = @({powershell_names}); $requested = $false; "
            "foreach ($name in $names) { "
            "Get-Process -ErrorAction SilentlyContinue | "
            "Where-Object { $_.ProcessName -eq $name } | "
            "ForEach-Object { if ($_.CloseMainWindow()) { $requested = $true } } "
            "}; if ($requested) { exit 0 } else { exit 1 }"
        )
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        return result.returncode == 0

    if application.platform == "macos":
        app_name = application.name.replace("\\", "\\\\").replace('"', '\\"')
        script = f'tell application "{app_name}" to quit'
        result = subprocess.run(
            ["osascript", "-e", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        return result.returncode == 0

    if application.platform == "linux":
        pkill = shutil.which("pkill")
        if not pkill:
            raise RuntimeError("Não encontrei pkill para fechar aplicativos.")
        for name in _application_process_names(application):
            result = subprocess.run(
                [pkill, "-TERM", "-x", "-i", name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            if result.returncode == 0:
                return True
        return False

    raise RuntimeError(
        f"Fechar aplicativos não é compatível com {application.platform}."
    )


def close_program(program: str) -> str:
    program = program.strip()
    try:
        index = get_application_index()
        applications = index.search(program)
        if not applications:
            applications = index.discover_targeted(program)
        if not applications:
            return f"Não encontrei o aplicativo {program} instalado."

        application = applications[0]
        if _request_application_close(application):
            return f"Fechei {application.name}."
        return f"O aplicativo {application.name} não está aberto ou não pôde ser fechado."
    except (
        OSError,
        sqlite3.Error,
        RuntimeError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        return f"Erro ao fechar o programa {program}: {error}"


def open_personal_site(site: str) -> str:
    """Open a personal site with the user's normal Firefox profile."""
    target_url = _normalize_personal_site(site)
    if target_url == WHATSAPP_URL:
        return _open_whatsapp_web()

    try:
        index = get_application_index()
        applications = index.search("firefox")
        if not applications:
            applications = index.discover_targeted("firefox")
        if not applications:
            return "Não encontrei o Firefox instalado."

        application = applications[0]
        if not _application_is_available(application):
            index.remove(application.app_id)
            applications = index.discover_targeted("firefox")
            if not applications or not _application_is_available(applications[0]):
                return "Não encontrei o Firefox instalado."
            application = applications[0]

        # Sem -profile: o Firefox usa o perfil normal do usuário, ao contrário
        # do BrowserController, que passa explicitamente o perfil da Betty.
        _launch_application(application, [target_url])
        return f"Abrindo {target_url} no seu Firefox."
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        return f"Erro ao abrir {target_url} no Firefox: {error}"


def open_steam_game(game: str) -> str:
    if game not in STEAM_GAMES:
        return f"Não conheço o jogo {game}. eu diria"

    try:
        subprocess.Popen(
            [
                "steam",
                f"steam://run/{STEAM_GAMES[game]}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        return f"Erro ao abrir o jogo {game}: {error}"

    return f"Abrindo {game}.eu diria"
