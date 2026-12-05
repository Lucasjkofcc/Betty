import os
import platform
import sys
from pathlib import Path


def current_platform() -> str:
    if os.environ.get("PREFIX", "").startswith("/data/data/com.termux"):
        return "android"
    if sys.platform.startswith("android"):
        return "android"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return platform.system().lower() or "unknown"


def is_android() -> bool:
    return current_platform() == "android"


def betty_data_dir() -> Path:
    override = os.environ.get("BETTY_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif is_android():
        path = Path.home() / "betty"
    elif os.name == "nt":
        path = Path(os.environ.get("APPDATA", Path.home())) / "Betty"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "Betty"
    path.mkdir(parents=True, exist_ok=True)
    return path
