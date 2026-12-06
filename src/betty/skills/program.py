import os
import shutil
import sqlite3
import subprocess
from collections import Counter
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


def _format_ambiguous(program: str, applications: list[Application]) -> str:
    counts = Counter(application.name.casefold() for application in applications)
    labels = []
    for application in applications[:5]:
        name = application.name
        if counts[name.casefold()] > 1:
            name = f"{name} ({Path(application.command[0]).name})"
        labels.append(name)
    names = ", ".join(labels)
    return (
        f"Encontrei mais de um aplicativo para {program}: {names}. "
        "Diga o nome completo do aplicativo."
    )


def open_program(program: str) -> str:
    program = program.strip()
    is_whatsapp = program.casefold() == "whatsapp"
    target = "firefox" if is_whatsapp else program
    arguments = [WHATSAPP_URL] if is_whatsapp else []

    try:
        index = get_application_index()
        applications = index.search(target)
        if not applications:
            applications = index.discover_targeted(target)
        if not applications:
            return f"Não encontrei o aplicativo {program} instalado."
        if len(applications) > 1:
            return _format_ambiguous(program, applications)

        application = applications[0]
        if not _application_is_available(application):
            index.remove(application.app_id)
            applications = index.discover_targeted(target)
            if not applications:
                return f"Não encontrei o aplicativo {program} instalado."
            if len(applications) > 1:
                return _format_ambiguous(program, applications)
            application = applications[0]
            if not _application_is_available(application):
                index.remove(application.app_id)
                return f"Não encontrei o aplicativo {program} instalado."

        _launch_application(application, arguments)
        return f"Abrindo {program}. eu diria"
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        return f"Erro ao abrir o programa {program}: {error}"


def open_personal_site(site: str) -> str:
    """Open a personal site with the user's normal Firefox profile."""
    target_url = _normalize_personal_site(site)
    try:
        index = get_application_index()
        applications = index.search("firefox")
        if not applications:
            applications = index.discover_targeted("firefox")
        if not applications:
            return "Não encontrei o Firefox instalado."
        if len(applications) > 1:
            return _format_ambiguous("Firefox", applications)

        application = applications[0]
        if not _application_is_available(application):
            index.remove(application.app_id)
            applications = index.discover_targeted("firefox")
            if not applications or not _application_is_available(applications[0]):
                return "Não encontrei o Firefox instalado."
            if len(applications) > 1:
                return _format_ambiguous("Firefox", applications)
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
