import configparser
import difflib
import hashlib
import json
import locale
import locale
import os
import platform as system_platform
import plistlib
import re
import shlex
import shutil
import sqlite3
import subprocess
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path


RESCAN_INTERVAL_SECONDS = 24 * 60 * 60
REFRESH_RETRY_SECONDS = 60
FUZZY_MATCH_THRESHOLD = 0.78


@dataclass(frozen=True)
class Application:
    app_id: str
    name: str
    normalized_name: str
    aliases: tuple[str, ...]
    command: tuple[str, ...]
    launch_kind: str
    platform: str
    source: str
    source_key: str
    fingerprint: str


def normalize_name(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character) and character.isalnum()
    )


def _matches_query(query: str, *names: str) -> bool:
    normalized_query = normalize_name(query)
    if not normalized_query:
        return False
    for name in names:
        normalized_name = normalize_name(name)
        if normalized_name == normalized_query:
            return True
        if len(normalized_query) >= 3 and (
            normalized_query in normalized_name or normalized_name in normalized_query
        ):
            return True
    return False


def _absolute_path(path: Path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _file_metadata(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def create_application(
    name: str,
    aliases: tuple[str, ...] | list[str],
    command: tuple[str, ...] | list[str],
    launch_kind: str,
    platform: str,
    source: str,
    source_key: str,
    metadata: object = None,
) -> Application:
    command_tuple = tuple(str(argument) for argument in command)
    if not name.strip() or not command_tuple:
        raise ValueError("An application requires a display name and a launch command.")

    clean_aliases = tuple(
        dict.fromkeys(alias.strip() for alias in aliases if alias.strip() and alias != name)
    )
    target = command_tuple[0]
    if launch_kind == "exec":
        target = _absolute_path(Path(target))
    identity = "\0".join((platform, launch_kind, target.casefold()))
    app_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    values = {
        "name": name.strip(),
        "aliases": clean_aliases,
        "command": command_tuple,
        "launch_kind": launch_kind,
        "platform": platform,
        "source": source,
        "source_key": source_key,
        "metadata": metadata,
    }
    fingerprint = hashlib.sha256(
        json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return Application(
        app_id=app_id,
        name=name.strip(),
        normalized_name=normalize_name(name),
        aliases=clean_aliases,
        command=command_tuple,
        launch_kind=launch_kind,
        platform=platform,
        source=source,
        source_key=source_key,
        fingerprint=fingerprint,
    )


def _source_priority(source: str) -> int:
    return {
        "linux-desktop": 0,
        "windows-registry": 0,
        "windows-start-menu": 1,
        "mac-application": 0,
        "path": 2,
    }.get(source, 3)


def _merged_fingerprint(application: Application, aliases: tuple[str, ...]) -> str:
    values = {
        "name": application.name,
        "normalized_name": application.normalized_name,
        "aliases": aliases,
        "command": application.command,
        "launch_kind": application.launch_kind,
        "platform": application.platform,
        "source": application.source,
        "source_key": application.source_key,
    }
    return hashlib.sha256(
        json.dumps(values, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _merge_discovered(applications: list[Application]) -> list[Application]:
    merged: dict[str, Application] = {}
    for application in applications:
        existing = merged.get(application.app_id)
        if existing is None:
            merged[application.app_id] = application
            continue

        preferred = (
            application
            if _source_priority(application.source) <= _source_priority(existing.source)
            else existing
        )
        aliases = tuple(
            sorted(
                {
                    *existing.aliases,
                    existing.name,
                    *application.aliases,
                    application.name,
                }
                - {preferred.name},
                key=str.casefold,
            )
        )
        merged[application.app_id] = replace(
            preferred,
            aliases=aliases,
            fingerprint=_merged_fingerprint(preferred, aliases),
        )
    return list(merged.values())


def _platform_name() -> str:
    current_platform = system_platform.system().casefold()
    if current_platform == "windows":
        return "windows"
    if current_platform == "darwin":
        return "macos"
    if current_platform == "linux":
        return "linux"
    return current_platform


def default_database_path(platform: str | None = None) -> Path:
    current_platform = platform or _platform_name()
    if current_platform == "windows":
        root = os.environ.get("LOCALAPPDATA")
        base = Path(root) if root else Path.home() / "AppData/Local"
        return base / "Betty" / "applications.sqlite3"
    if current_platform == "macos":
        return Path.home() / "Library/Caches/Betty/applications.sqlite3"
    cache_home = os.environ.get("XDG_CACHE_HOME")
    base = Path(cache_home) if cache_home else Path.home() / ".cache"
    return base / "betty" / "applications.sqlite3"


def _path_directories() -> list[Path]:
    return list(
        dict.fromkeys(
            Path(item).expanduser()
            for item in os.environ.get("PATH", "").split(os.pathsep)
            if item
        )
    )


def _watch_directories(platform: str) -> list[tuple[Path, bool]]:
    directories = [(directory, False) for directory in _path_directories()]
    if platform == "linux":
        directories.extend((directory, True) for directory in _linux_desktop_directories())
    elif platform == "windows":
        directories.extend((directory, True) for directory in _windows_start_menu_directories())
        directories.extend((root, True) for root in _windows_application_roots())
    elif platform == "macos":
        directories.extend(
            (directory, True)
            for directory in (
                Path("/Applications"),
                Path.home() / "Applications",
                Path("/System/Applications"),
            )
        )
    unique = {}
    for directory, recursive in directories:
        if directory.exists():
            unique[directory] = unique.get(directory, False) or recursive
    return list(unique.items())


def _path_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    applications = []
    complete = True
    allowed_extensions = (
        {".exe", ".com", ".bat", ".cmd"} if platform == "windows" else None
    )
    for directory in _path_directories():
        if not directory.exists():
            continue
        try:
            entries = list(directory.iterdir())
        except OSError:
            complete = False
            continue

        for path in entries:
            try:
                if not path.is_file():
                    continue
                if query is not None and not _matches_query(
                    query, path.stem, path.name
                ):
                    continue
                if allowed_extensions is not None:
                    if path.suffix.casefold() not in allowed_extensions:
                        continue
                elif not os.access(path, os.X_OK):
                    continue
                metadata = _file_metadata(path)
                applications.append(
                    create_application(
                        name=path.stem,
                        aliases=(path.name,),
                        command=(str(path),),
                        launch_kind=(
                            "windows-script"
                            if platform == "windows" and path.suffix.casefold() in {".bat", ".cmd"}
                            else "exec"
                        ),
                        platform=platform,
                        source="path",
                        source_key=_absolute_path(path),
                        metadata=metadata,
                    )
                )
            except OSError:
                complete = False
    return applications, complete


def _linux_desktop_directories() -> list[Path]:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    directories = [data_home / "applications"]
    directories.extend(
        Path(directory) / "applications"
        for directory in data_dirs.split(os.pathsep)
        if directory
    )
    directories.extend(
        [
            Path.home() / ".local/share/flatpak/exports/share/applications",
            Path("/var/lib/flatpak/exports/share/applications"),
            Path("/var/lib/snapd/desktop/applications"),
        ]
    )
    return list(dict.fromkeys(directories))


def _localized_desktop_name(entry: configparser.SectionProxy) -> str:
    try:
        current_locale = locale.getlocale()[0] or ""
    except (ValueError, TypeError):
        current_locale = ""
    locale_keys = []
    if current_locale:
        locale_keys.extend(
            (
                f"name[{current_locale}]",
                f"name[{current_locale.replace('_', '-')}]",
            )
        )
    for key in locale_keys:
        if entry.get(key):
            return entry[key]
    return entry.get("name", "")


def _desktop_exec_arguments(value: str, name: str, desktop_file: Path) -> list[str]:
    try:
        arguments = shlex.split(value)
    except ValueError:
        return []

    result = []
    field_codes = re.compile(r"%(?:[fFuUdDnNickvm]|%)")
    for argument in arguments:
        if argument in {"%f", "%F", "%u", "%U", "%i"}:
            continue
        argument = argument.replace("%c", name).replace("%k", str(desktop_file))
        argument = field_codes.sub("", argument)
        if argument:
            result.append(argument)
    return result


def _desktop_application(
    desktop_file: Path,
    platform: str,
    query: str | None = None,
) -> Application | None:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(desktop_file, encoding="utf-8")
        entry = parser["Desktop Entry"]
        if entry.get("type", "Application").casefold() != "application":
            return None
        if entry.getboolean("hidden", fallback=False) or entry.getboolean(
            "nodisplay", fallback=False
        ):
            return None
    except (OSError, KeyError, ValueError, configparser.Error):
        return None

    name = _localized_desktop_name(entry)
    command_text = entry.get("exec", "").strip()
    if not name or not command_text:
        return None

    try_exec = entry.get("tryexec", "").strip()
    if try_exec and not (
        Path(try_exec).is_file()
        if os.path.isabs(try_exec)
        else shutil.which(try_exec)
    ):
        return None

    command = _desktop_exec_arguments(command_text, name, desktop_file)
    if not command:
        return None
    command_name = Path(command[0]).name
    aliases = [desktop_file.stem, command_name]
    aliases.extend(
        value
        for key, value in entry.items()
        if key.startswith("name[") and value
    )
    if query is not None and not _matches_query(query, name, *aliases):
        return None
    resolved = shutil.which(command[0])
    if resolved:
        command[0] = resolved

    return create_application(
        name=name,
        aliases=aliases,
        command=command,
        launch_kind="exec",
        platform=platform,
        source="linux-desktop",
        source_key=_absolute_path(desktop_file),
        metadata=(_file_metadata(desktop_file), command_text),
    )


def _linux_desktop_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    applications = []
    complete = True
    for directory in _linux_desktop_directories():
        if not directory.exists():
            continue
        try:
            for desktop_file in directory.rglob("*.desktop"):
                application = _desktop_application(desktop_file, platform, query)
                if application is not None:
                    applications.append(application)
        except OSError:
            complete = False
    return applications, complete


def _windows_start_menu_directories() -> list[Path]:
    directories = []
    for variable in ("APPDATA", "PROGRAMDATA"):
        value = os.environ.get(variable)
        if value:
            directories.append(
                Path(value) / "Microsoft/Windows/Start Menu/Programs"
            )
    return directories


def _windows_application_roots() -> list[Path]:
    roots = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        value = os.environ.get(variable)
        if value:
            roots.append(Path(value))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        roots.append(Path(local_app_data) / "Programs")
    return list(dict.fromkeys(roots))


def _windows_shortcut_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    applications = []
    complete = True
    for directory in _windows_start_menu_directories():
        if not directory.exists():
            continue
        try:
            for shortcut in directory.rglob("*.lnk"):
                if query is not None and not _matches_query(query, shortcut.stem):
                    continue
                applications.append(
                    create_application(
                        name=shortcut.stem,
                        aliases=(shortcut.name,),
                        command=(str(shortcut),),
                        launch_kind="shortcut",
                        platform=platform,
                        source="windows-start-menu",
                        source_key=_absolute_path(shortcut),
                        metadata=_file_metadata(shortcut),
                    )
                )
        except OSError:
            complete = False
    return applications, complete


def _windows_program_files_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    roots = _windows_application_roots()
    applications = []
    complete = True
    for root in roots:
        if not root.exists():
            continue
        try:
            candidates = list(root.glob("*.exe"))
            for child in root.iterdir():
                if child.is_dir() and (
                    query is None or _matches_query(query, child.name)
                ):
                    candidates.extend(child.glob("*.exe"))
        except OSError:
            complete = False
            continue

        for executable in candidates:
            if executable.stem.casefold().startswith(("unins", "uninstall")):
                continue
            app_name = executable.parent.name if executable.parent != root else executable.stem
            if query is not None and not _matches_query(
                query, app_name, executable.stem
            ):
                continue
            applications.append(
                create_application(
                    name=app_name,
                    aliases=(executable.stem, executable.name),
                    command=(str(executable),),
                    launch_kind="exec",
                    platform=platform,
                    source="windows-program-files",
                    source_key=_absolute_path(executable),
                    metadata=_file_metadata(executable),
                )
            )
    return applications, complete


def _registry_executable(display_icon: str, install_location: str, display_name: str) -> Path | None:
    icon_match = re.match(r'^\s*"?(.+?\.exe)(?:"|,\s*-?\d+|$)', display_icon, re.IGNORECASE)
    if icon_match:
        candidate = Path(os.path.expandvars(icon_match.group(1)))
        if candidate.is_file():
            return candidate

    if not install_location:
        return None
    install = Path(os.path.expandvars(install_location))
    try:
        candidates = list(install.glob("*.exe"))
    except OSError:
        return None
    target_name = normalize_name(display_name)
    matching = [
        path for path in candidates
        if normalize_name(path.stem) == target_name
    ]
    if matching:
        return matching[0]
    return candidates[0] if len(candidates) == 1 else None


def _windows_registry_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    try:
        import winreg
    except ImportError:
        return [], True

    applications = []
    complete = True
    uninstall_key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    hives = (
        ("user", winreg.HKEY_CURRENT_USER),
        ("machine", winreg.HKEY_LOCAL_MACHINE),
    )
    views = tuple(
        dict.fromkeys(
            (
                0,
                getattr(winreg, "KEY_WOW64_32KEY", 0),
                getattr(winreg, "KEY_WOW64_64KEY", 0),
            )
        )
    )
    for hive_name, hive in hives:
        for view in views:
            try:
                root = winreg.OpenKey(hive, uninstall_key, 0, winreg.KEY_READ | view)
            except FileNotFoundError:
                continue
            except OSError:
                complete = False
                continue
            with root:
                index = 0
                while True:
                    try:
                        key_name = winreg.EnumKey(root, index)
                    except OSError as error:
                        if getattr(error, "winerror", None) != 259:
                            complete = False
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(root, key_name) as app_key:
                            def value_or_default(value_name, default=""):
                                try:
                                    return winreg.QueryValueEx(app_key, value_name)[0]
                                except FileNotFoundError:
                                    return default

                            display_name = value_or_default("DisplayName")
                            if not isinstance(display_name, str) or not display_name.strip():
                                continue
                            if value_or_default("SystemComponent", 0):
                                continue
                            display_icon = value_or_default("DisplayIcon")
                            install_location = value_or_default("InstallLocation")
                    except FileNotFoundError:
                        continue
                    except OSError:
                        complete = False
                        continue

                    if query is not None and not _matches_query(query, display_name):
                        continue

                    executable = _registry_executable(
                        str(display_icon),
                        str(install_location),
                        display_name,
                    )
                    if executable is None:
                        continue
                    applications.append(
                        create_application(
                            name=display_name,
                            aliases=(executable.stem, key_name),
                            command=(str(executable),),
                            launch_kind="exec",
                            platform=platform,
                            source="windows-registry",
                            source_key=f"{hive_name}:{view}:{key_name}",
                            metadata=_file_metadata(executable),
                        )
                    )
    return applications, complete


def _windows_store_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if powershell is None:
        return [], True
    script = (
        "Get-StartApps | Select-Object Name,AppID | "
        "ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command", script],
            check=True,
            capture_output=True,
            text=True,
            encoding=locale.getpreferredencoding(False),
            errors="replace",
            timeout=15,
        )
        entries = json.loads(result.stdout or "[]")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return [], False

    if isinstance(entries, dict):
        entries = [entries]
    applications = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("Name")
        app_id = entry.get("AppID")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(app_id, str) or not app_id.strip():
            continue
        if query is not None and not _matches_query(query, name, app_id):
            continue
        applications.append(
            create_application(
                name=name,
                aliases=(app_id,),
                command=(app_id,),
                launch_kind="windows-store",
                platform=platform,
                source="windows-store",
                source_key=app_id,
            )
        )
    return applications, True


def _mac_application_record(bundle: Path, platform: str) -> Application:
    name = bundle.stem
    aliases = [bundle.name]
    plist_path = bundle / "Contents" / "Info.plist"
    bundle_id = ""
    try:
        with plist_path.open("rb") as file:
            info = plistlib.load(file)
        name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or name)
        bundle_id = info.get("CFBundleIdentifier") or ""
        if bundle_id:
            aliases.append(str(bundle_id))
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException):
        pass

    return create_application(
        name=name,
        aliases=aliases,
        command=(str(bundle),),
        launch_kind="mac-application",
        platform=platform,
        source="mac-application",
        source_key=_absolute_path(bundle),
        metadata=(_file_metadata(plist_path), name, str(bundle_id)),
    )


def application_from_path(path: str | Path, platform: str | None = None) -> Application | None:
    current_platform = platform or _platform_name()
    changed_path = Path(path)

    if current_platform == "linux":
        if changed_path.suffix.casefold() == ".desktop" and changed_path.is_file():
            return _desktop_application(changed_path, current_platform)
        if changed_path.is_file() and os.access(changed_path, os.X_OK):
            return create_application(
                name=changed_path.stem,
                aliases=(changed_path.name,),
                command=(str(changed_path),),
                launch_kind="exec",
                platform=current_platform,
                source="filesystem-event",
                source_key=_absolute_path(changed_path),
                metadata=_file_metadata(changed_path),
            )
        return None

    if current_platform == "windows":
        if changed_path.suffix.casefold() == ".lnk" and changed_path.is_file():
            return create_application(
                name=changed_path.stem,
                aliases=(changed_path.name,),
                command=(str(changed_path),),
                launch_kind="shortcut",
                platform=current_platform,
                source="windows-start-menu",
                source_key=_absolute_path(changed_path),
                metadata=_file_metadata(changed_path),
            )
        if changed_path.suffix.casefold() not in {".exe", ".com", ".bat", ".cmd"}:
            return None
        if not changed_path.is_file():
            return None

        parent_name = changed_path.parent.name
        watched_roots = (
            _path_directories()
            + _windows_application_roots()
        )
        if any(
            _absolute_path(root) == _absolute_path(changed_path.parent)
            for root in watched_roots
        ):
            parent_name = changed_path.stem
        if parent_name.casefold() in {"bin", "x64", "x86", "lib", "helpers"}:
            parent_name = changed_path.parent.parent.name or changed_path.stem
        return create_application(
            name=parent_name,
            aliases=(changed_path.stem, changed_path.name),
            command=(str(changed_path),),
            launch_kind=(
                "windows-script"
                if changed_path.suffix.casefold() in {".bat", ".cmd"}
                else "exec"
            ),
            platform=current_platform,
            source="filesystem-event",
            source_key=_absolute_path(changed_path),
            metadata=_file_metadata(changed_path),
        )

    if current_platform == "macos":
        bundle = changed_path if changed_path.suffix.casefold() == ".app" else next(
            (parent for parent in changed_path.parents if parent.suffix.casefold() == ".app"),
            None,
        )
        if bundle is not None and bundle.exists():
            return _mac_application_record(bundle, current_platform)
    return None


def _mac_applications(
    platform: str,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    roots = (Path("/Applications"), Path.home() / "Applications", Path("/System/Applications"))
    applications = []
    complete = True
    mdfind = shutil.which("mdfind")
    if mdfind:
        try:
            predicate = "kMDItemContentType == 'com.apple.application-bundle'"
            if query is not None:
                escaped_query = (
                    query.replace("\\", "\\\\")
                    .replace('"', '\\"')
                    .replace("*", "\\*")
                    .replace("?", "\\?")
                )
                predicate += f' && kMDItemDisplayName == "*{escaped_query}*"cd'
            result = subprocess.run(
                [mdfind, predicate],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            for value in result.stdout.splitlines():
                bundle = Path(value)
                if bundle.suffix == ".app" and bundle.exists():
                    application = _mac_application_record(bundle, platform)
                    if query is None or _matches_query(
                        query, application.name, *application.aliases
                    ):
                        applications.append(application)
        except (OSError, subprocess.SubprocessError):
            complete = False
    for root in roots:
        if not root.exists():
            continue
        try:
            for directory, subdirectories, _ in os.walk(root):
                for name in tuple(subdirectories):
                    if name.casefold().endswith(".app"):
                        bundle = Path(directory) / name
                        application = _mac_application_record(bundle, platform)
                        if query is None or _matches_query(
                            query, application.name, *application.aliases
                        ):
                            applications.append(application)
                        subdirectories.remove(name)
        except OSError:
            complete = False
    return applications, complete


def discover_applications(
    platform: str | None = None,
    *,
    query: str | None = None,
) -> tuple[list[Application], bool]:
    current_platform = platform or _platform_name()
    applications, complete = _path_applications(current_platform, query)

    if current_platform == "linux":
        desktop_apps, desktop_complete = _linux_desktop_applications(
            current_platform, query
        )
        applications.extend(desktop_apps)
        complete = complete and desktop_complete
    elif current_platform == "windows":
        discovered = (
            _windows_shortcut_applications(current_platform, query),
            _windows_program_files_applications(current_platform, query),
            _windows_registry_applications(current_platform, query),
            _windows_store_applications(current_platform, query),
        )
        for records, source_complete in discovered:
            applications.extend(records)
            complete = complete and source_complete
    elif current_platform == "macos":
        mac_apps, mac_complete = _mac_applications(current_platform, query)
        applications.extend(mac_apps)
        complete = complete and mac_complete

    return _merge_discovered(applications), complete


def discover_application_by_name(
    query: str,
    platform: str | None = None,
) -> list[Application]:
    current_platform = platform or _platform_name()
    applications, complete = _path_applications(current_platform, query)
    if current_platform == "linux":
        desktop_apps, source_complete = _linux_desktop_applications(
            current_platform, query
        )
        applications.extend(desktop_apps)
        complete = complete and source_complete
    elif current_platform == "windows":
        sources = (
            _windows_program_files_applications,
            _windows_registry_applications,
            _windows_shortcut_applications,
            _windows_store_applications,
        )
        for source in sources:
            found, source_complete = source(current_platform, query)
            applications.extend(found)
            complete = complete and source_complete
            merged = _merge_discovered(applications)
            exact = _exact_matches(merged, query)
            if exact:
                return exact
    elif current_platform == "macos":
        mac_apps, source_complete = _mac_applications(current_platform, query)
        applications.extend(mac_apps)
        complete = complete and source_complete

    applications = _merge_discovered(applications)
    exact = _exact_matches(applications, query)
    if exact:
        return exact
    if not applications and not complete:
        raise RuntimeError(
            f"Não foi possível consultar todas as fontes de aplicativos para {query}."
        )
    return applications


def _exact_matches(
    applications: list[Application],
    query: str,
) -> list[Application]:
    normalized_query = normalize_name(query)
    if not normalized_query:
        return []
    return [
        application
        for application in applications
        if application.normalized_name == normalized_query
        or any(normalize_name(alias) == normalized_query for alias in application.aliases)
    ]


class ApplicationIndex:
    def __init__(
        self,
        database_path: str | Path | None = None,
        *,
        platform: str | None = None,
        rescan_interval: float = RESCAN_INTERVAL_SECONDS,
    ):
        self.platform = platform or _platform_name()
        self.database_path = Path(database_path or default_database_path(self.platform))
        self.rescan_interval = rescan_interval
        self._lock = threading.RLock()
        self._database_lock = threading.Lock()
        self._refresh_event = threading.Event()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._observer = None
        self._pending_queries: set[str] = set()
        self._full_refresh_requested = False
        self._last_refresh_request = 0.0
        self._applications: dict[str, Application] = {}
        self._targeted_updates: dict[str, float] = {}
        self._by_display_name: dict[str, list[Application]] = {}
        self._by_normalized_name: dict[str, list[Application]] = {}
        self._by_alias: dict[str, list[Application]] = {}
        self._by_normalized_alias: dict[str, list[Application]] = {}
        self._last_scan = self._initialize_database()
        self._load_cache()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout = 10000")
            yield connection
        finally:
            connection.close()

    def _initialize_database(self) -> float | None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS applications (
                        app_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        normalized_name TEXT NOT NULL,
                        aliases_json TEXT NOT NULL,
                        command_json TEXT NOT NULL,
                        launch_kind TEXT NOT NULL,
                        platform TEXT NOT NULL,
                        source TEXT NOT NULL,
                        source_key TEXT NOT NULL,
                        fingerprint TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_applications_name
                    ON applications (platform, normalized_name)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS application_index_metadata (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
            row = connection.execute(
                "SELECT value FROM application_index_metadata WHERE key = 'last_refresh_attempt'"
            ).fetchone()
        if row is None:
            return None
        try:
            return float(row["value"])
        except (TypeError, ValueError):
            return None

    def _load_cache(self) -> None:
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT app_id, name, normalized_name, aliases_json, command_json,
                           launch_kind, platform, source, source_key, fingerprint
                    FROM applications
                    WHERE platform = ?
                    """,
                    (self.platform,),
                ).fetchall()
        except sqlite3.DatabaseError as error:
            raise RuntimeError(f"Não foi possível carregar o índice de aplicativos: {error}") from error

        applications = {}
        for row in rows:
            try:
                application = Application(
                    app_id=row["app_id"],
                    name=row["name"],
                    normalized_name=row["normalized_name"],
                    aliases=tuple(json.loads(row["aliases_json"])),
                    command=tuple(json.loads(row["command_json"])),
                    launch_kind=row["launch_kind"],
                    platform=row["platform"],
                    source=row["source"],
                    source_key=row["source_key"],
                    fingerprint=row["fingerprint"],
                )
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                raise RuntimeError(
                    f"O índice contém um registro de aplicativo inválido: {error}"
                ) from error
            applications[application.app_id] = application
        with self._lock:
            self._applications = applications
            self._rebuild_lookups()

    def _rebuild_lookups(self) -> None:
        self._by_display_name = {}
        self._by_normalized_name = {}
        self._by_alias = {}
        self._by_normalized_alias = {}
        for application in self._applications.values():
            self._add_to_lookups(application)

    def _add_to_lookups(self, application: Application) -> None:
        self._by_display_name.setdefault(
            application.name.casefold().strip(), []
        ).append(application)
        if application.normalized_name:
            self._by_normalized_name.setdefault(
                application.normalized_name, []
            ).append(application)
        for alias in application.aliases:
            if not alias.strip():
                continue
            self._by_alias.setdefault(alias.casefold().strip(), []).append(application)
            normalized = normalize_name(alias)
            if normalized:
                self._by_normalized_alias.setdefault(normalized, []).append(application)

    @staticmethod
    def _remove_lookup_entry(
        lookup: dict[str, list[Application]],
        key: str,
        app_id: str,
    ) -> None:
        matches = lookup.get(key)
        if matches is None:
            return
        remaining = [application for application in matches if application.app_id != app_id]
        if remaining:
            lookup[key] = remaining
        else:
            lookup.pop(key, None)

    def _remove_from_lookups(self, application: Application) -> None:
        app_id = application.app_id
        self._remove_lookup_entry(
            self._by_display_name, application.name.casefold().strip(), app_id
        )
        self._remove_lookup_entry(
            self._by_normalized_name, application.normalized_name, app_id
        )
        for alias in application.aliases:
            self._remove_lookup_entry(self._by_alias, alias.casefold().strip(), app_id)
            self._remove_lookup_entry(
                self._by_normalized_alias, normalize_name(alias), app_id
            )

    @staticmethod
    def _deduplicate(applications: list[Application]) -> list[Application]:
        unique = {}
        for application in applications:
            key = (application.launch_kind, application.command)
            existing = unique.get(key)
            if existing is None or _source_priority(application.source) < _source_priority(
                existing.source
            ):
                unique[key] = application
        return list(unique.values())

    def search(self, query: str) -> list[Application]:
        exact_query = query.casefold().strip()
        normalized_query = normalize_name(query)
        if not normalized_query:
            return []

        with self._lock:
            official_exact = self._by_display_name.get(exact_query, [])
            if official_exact:
                return self._deduplicate(list(official_exact))
            alias_exact = self._by_alias.get(exact_query, [])
            if alias_exact:
                return self._deduplicate(list(alias_exact))
            official_normalized = self._by_normalized_name.get(normalized_query, [])
            if official_normalized:
                return self._deduplicate(list(official_normalized))
            alias_normalized = self._by_normalized_alias.get(normalized_query, [])
            if alias_normalized:
                return self._deduplicate(list(alias_normalized))

            scores = {}
            for application in self._applications.values():
                names = (application.normalized_name,) + tuple(
                    normalize_name(alias) for alias in application.aliases
                )
                comparable_names = [name for name in names if name]
                if not comparable_names:
                    continue
                score = max(
                    (
                        0.86
                        if normalized_query in name or name in normalized_query
                        else difflib.SequenceMatcher(None, normalized_query, name).ratio()
                    )
                    for name in comparable_names
                )
                if score >= FUZZY_MATCH_THRESHOLD:
                    scores[application.app_id] = (score, application)

            if not scores:
                return []
            best_score = max(score for score, _ in scores.values())
            matches = [
                application
                for score, application in scores.values()
                if best_score - score <= 0.05
            ]
            return self._deduplicate(
                sorted(matches, key=lambda application: application.name.casefold())[:5]
            )

    def _apply_cache_changes(
        self,
        applications: list[Application],
        removed_ids: list[str],
    ) -> None:
        with self._lock:
            for app_id in removed_ids:
                existing = self._applications.pop(app_id, None)
                if existing is not None:
                    self._remove_from_lookups(existing)
            for application in applications:
                existing = self._applications.get(application.app_id)
                if existing is not None:
                    self._remove_from_lookups(existing)
                self._applications[application.app_id] = application
                self._add_to_lookups(application)

    def reconcile(
        self,
        applications: list[Application],
        *,
        scan_complete: bool,
        scan_started_at: float | None = None,
    ) -> tuple[int, int]:
        applications = [app for app in applications if app.platform == self.platform]
        desired = {application.app_id: application for application in applications}
        changed_count = 0
        changed_applications = []
        removed_ids: list[str] = []
        with self._database_lock:
            protected_ids = {
                app_id
                for app_id, updated_at in self._targeted_updates.items()
                if updated_at > (scan_started_at or 0.0)
            }
            with self._connection() as connection:
                with connection:
                    existing_rows = connection.execute(
                        """
                        SELECT app_id, fingerprint FROM applications
                        WHERE platform = ?
                        """,
                        (self.platform,),
                    ).fetchall()
                    existing = {row["app_id"]: row["fingerprint"] for row in existing_rows}

                    for application in desired.values():
                        if application.app_id in protected_ids:
                            continue
                        if existing.get(application.app_id) == application.fingerprint:
                            continue
                        connection.execute(
                            """
                            INSERT INTO applications (
                                app_id, name, normalized_name, aliases_json, command_json,
                                launch_kind, platform, source, source_key, fingerprint
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(app_id) DO UPDATE SET
                                name = excluded.name,
                                normalized_name = excluded.normalized_name,
                                aliases_json = excluded.aliases_json,
                                command_json = excluded.command_json,
                                launch_kind = excluded.launch_kind,
                                platform = excluded.platform,
                                source = excluded.source,
                                source_key = excluded.source_key,
                                fingerprint = excluded.fingerprint
                            """,
                            (
                                application.app_id,
                                application.name,
                                application.normalized_name,
                                json.dumps(application.aliases, ensure_ascii=False),
                                json.dumps(application.command, ensure_ascii=False),
                                application.launch_kind,
                                application.platform,
                                application.source,
                                application.source_key,
                                application.fingerprint,
                            ),
                        )
                        changed_count += 1
                        changed_applications.append(application)

                    if scan_complete:
                        removed_ids = [
                            app_id for app_id in existing
                            if app_id not in desired
                            and self._targeted_updates.get(app_id, 0.0)
                            <= (scan_started_at or 0.0)
                        ]
                        connection.executemany(
                            "DELETE FROM applications WHERE app_id = ?",
                            ((app_id,) for app_id in removed_ids),
                        )
                    last_scan = time.time()
                    connection.execute(
                        """
                        INSERT INTO application_index_metadata (key, value)
                        VALUES ('last_refresh_attempt', ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (str(last_scan),),
                    )
                    if scan_complete:
                        connection.execute(
                            """
                            INSERT INTO application_index_metadata (key, value)
                            VALUES ('last_complete_scan', ?)
                            ON CONFLICT(key) DO UPDATE SET value = excluded.value
                            """,
                            (str(last_scan),),
                        )
                        if scan_started_at is not None:
                            self._targeted_updates = {
                                app_id: updated_at
                                for app_id, updated_at in self._targeted_updates.items()
                                if updated_at > scan_started_at
                            }
                if last_scan is not None:
                    self._last_scan = last_scan

            self._apply_cache_changes(changed_applications, removed_ids)
            for app_id in removed_ids:
                self._targeted_updates.pop(app_id, None)
        return changed_count, len(removed_ids)

    def add_discovered(self, applications: list[Application]) -> int:
        applications = [app for app in applications if app.platform == self.platform]
        if not applications:
            return 0

        changed_count = 0
        changed_applications = []
        with self._database_lock:
            with self._lock:
                applications = [
                    _merge_discovered([self._applications[app.app_id], app])[0]
                    if app.app_id in self._applications
                    else app
                    for app in applications
                ]
            with self._connection() as connection:
                with connection:
                    for application in applications:
                        existing = connection.execute(
                            "SELECT fingerprint FROM applications WHERE app_id = ?",
                            (application.app_id,),
                        ).fetchone()
                        if existing is not None and existing["fingerprint"] == application.fingerprint:
                            continue
                        connection.execute(
                            """
                            INSERT INTO applications (
                                app_id, name, normalized_name, aliases_json, command_json,
                                launch_kind, platform, source, source_key, fingerprint
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(app_id) DO UPDATE SET
                                name = excluded.name,
                                normalized_name = excluded.normalized_name,
                                aliases_json = excluded.aliases_json,
                                command_json = excluded.command_json,
                                launch_kind = excluded.launch_kind,
                                platform = excluded.platform,
                                source = excluded.source,
                                source_key = excluded.source_key,
                                fingerprint = excluded.fingerprint
                            """,
                            (
                                application.app_id,
                                application.name,
                                application.normalized_name,
                                json.dumps(application.aliases, ensure_ascii=False),
                                json.dumps(application.command, ensure_ascii=False),
                                application.launch_kind,
                                application.platform,
                                application.source,
                                application.source_key,
                                application.fingerprint,
                            ),
                        )
                        changed_count += 1
                        changed_applications.append(application)
            self._apply_cache_changes(changed_applications, [])
            updated_at = time.monotonic()
            for application in applications:
                self._targeted_updates[application.app_id] = updated_at
        return changed_count

    def discover_targeted(self, query: str) -> list[Application]:
        applications = discover_application_by_name(query, self.platform)
        self.add_discovered(applications)
        return self.search(query)

    def remove(self, app_id: str) -> None:
        with self._database_lock:
            with self._connection() as connection:
                with connection:
                    connection.execute(
                        "DELETE FROM applications WHERE app_id = ? AND platform = ?",
                        (app_id, self.platform),
                    )
            self._apply_cache_changes([], [app_id])
            self._targeted_updates[app_id] = time.monotonic()

    def refresh(self) -> tuple[int, int, bool]:
        scan_started_at = time.monotonic()
        applications, scan_complete = discover_applications(self.platform)
        changed, removed = self.reconcile(
            applications,
            scan_complete=scan_complete,
            scan_started_at=scan_started_at,
        )
        return changed, removed, scan_complete

    def start_background_refresh(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._refresh_loop,
                name="betty-application-index",
                daemon=True,
            )
            self._worker.start()
            if (
                self._last_scan is None
                or time.time() - self._last_scan >= self.rescan_interval
            ):
                self._full_refresh_requested = True
                self._refresh_event.set()
        self._start_filesystem_observer()

    def _start_filesystem_observer(self) -> None:
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError as error:
            print(f"[Betty] Monitoramento de aplicativos indisponível: {error}")
            return

        index = self

        class RefreshOnChange(FileSystemEventHandler):
            def on_any_event(self, event):
                if event.event_type == "moved":
                    return
                if event.src_path:
                    index.handle_filesystem_event(
                        event.src_path,
                        event.event_type,
                        event.is_directory,
                    )

            def on_moved(self, event):
                index.handle_filesystem_event(
                    event.src_path,
                    "deleted",
                    event.is_directory,
                )
                index.handle_filesystem_event(
                    event.dest_path,
                    "created",
                    event.is_directory,
                )

        observer = Observer()
        scheduled = 0
        for directory, recursive in _watch_directories(self.platform):
            try:
                observer.schedule(RefreshOnChange(), str(directory), recursive=recursive)
                scheduled += 1
            except OSError as error:
                print(
                    f"[Betty] Não foi possível monitorar {directory}: {error}"
                )
        if not scheduled:
            observer.stop()
            return
        try:
            observer.start()
        except (OSError, RuntimeError) as error:
            observer.stop()
            print(f"[Betty] Não foi possível iniciar o monitor de aplicativos: {error}")
            return
        self._observer = observer

    def request_refresh(self) -> bool:
        now = time.monotonic()
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self.start_background_refresh()
            if now - self._last_refresh_request < REFRESH_RETRY_SECONDS:
                return False
            self._last_refresh_request = now
            self._full_refresh_requested = True
            self._refresh_event.set()
            return True

    def queue_targeted_discovery(self, query: str) -> None:
        query = query.strip()
        if not query:
            return
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self.start_background_refresh()
            self._pending_queries.add(query)
            self._refresh_event.set()

    def handle_filesystem_event(
        self,
        path: str | Path,
        event_type: str,
        is_directory: bool,
    ) -> None:
        changed_path = Path(path)
        if event_type == "deleted":
            self.remove_path(changed_path)
            return

        application = application_from_path(changed_path, self.platform)
        if application is not None:
            self.add_discovered([application])
            return
        if changed_path.suffix.casefold() == ".desktop":
            self.remove_path(changed_path)
        if is_directory and changed_path.name.casefold() not in {
            "bin",
            "cache",
            "contents",
            "data",
            "lib",
            "resources",
            "x64",
            "x86",
        }:
            self.queue_targeted_discovery(changed_path.name)

    def remove_path(self, path: str | Path) -> int:
        deleted_path = _absolute_path(Path(path))
        deleted_prefix = deleted_path.rstrip(os.sep) + os.sep
        with self._lock:
            removed = [
                (app_id, application)
                for app_id, application in self._applications.items()
                if (
                    application.source_key == deleted_path
                    or _absolute_path(Path(application.command[0])) == deleted_path
                    or application.source_key.startswith(deleted_prefix)
                    or _absolute_path(Path(application.command[0])).startswith(deleted_prefix)
                )
            ]
        app_ids = [app_id for app_id, _ in removed]
        if not app_ids:
            return 0

        with self._database_lock:
            with self._connection() as connection:
                with connection:
                    connection.executemany(
                        "DELETE FROM applications WHERE app_id = ? AND platform = ?",
                        ((app_id, self.platform) for app_id in app_ids),
                    )
            self._apply_cache_changes([], app_ids)
            for app_id in app_ids:
                self._targeted_updates[app_id] = time.monotonic()
        for _, application in removed:
            self.queue_targeted_discovery(application.name)
        return len(app_ids)

    def _refresh_loop(self) -> None:
        while not self._stop_event.is_set():
            requested = self._refresh_event.wait(self.rescan_interval)
            if self._stop_event.is_set():
                return
            if not requested:
                with self._lock:
                    self._full_refresh_requested = True
                self._refresh_event.set()
                continue
            self._refresh_event.clear()
            time.sleep(0.25)
            with self._lock:
                full_refresh = self._full_refresh_requested
                self._full_refresh_requested = False
                queries = tuple(self._pending_queries)
                self._pending_queries.clear()

            if full_refresh:
                try:
                    changed, removed, scan_complete = self.refresh()
                    if changed or removed:
                        print(
                            f"[Betty] Índice de aplicativos atualizado: "
                            f"{changed} adicionados/alterados, {removed} removidos."
                        )
                    if not scan_complete:
                        print(
                            "[Betty] A atualização do catálogo foi parcial; "
                            "mantive os registros de fontes não verificadas."
                        )
                except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                    print(
                        f"[Betty] Não foi possível atualizar o índice de aplicativos: {error}"
                    )
            for query in queries:
                try:
                    self.discover_targeted(query)
                except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                    print(
                        f"[Betty] Não foi possível atualizar o aplicativo "
                        f"{query}: {error}"
                    )

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        self._refresh_event.set()
        observer = self._observer
        if observer is not None:
            observer.stop()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=timeout)
        if observer is not None:
            observer.join(timeout=timeout)


_index: ApplicationIndex | None = None
_index_lock = threading.Lock()


def get_application_index() -> ApplicationIndex:
    global _index
    with _index_lock:
        if _index is None:
            _index = ApplicationIndex()
        index = _index
    index.start_background_refresh()
    return index


def initialize_application_index() -> ApplicationIndex:
    return get_application_index()


def stop_application_index() -> None:
    with _index_lock:
        index = _index
    if index is not None:
        index.stop()
