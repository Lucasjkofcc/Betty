import json
import shutil
import subprocess

from ..platform import is_android

try:
    import psutil
except ImportError:
    psutil = None


def _termux_battery() -> dict | None:
    command = shutil.which("termux-battery-status")
    if not command:
        return None
    try:
        result = subprocess.run(
            [command],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f"[Betty] Termux:API não conseguiu consultar a bateria: {error}")
        return None
    return data if isinstance(data, dict) else None


def _battery():
    if psutil is not None:
        try:
            battery = psutil.sensors_battery()
            if battery is not None:
                return {
                    "percent": battery.percent,
                    "power_plugged": battery.power_plugged,
                }
        except (NotImplementedError, OSError) as error:
            print(f"[Betty] psutil não conseguiu consultar a bateria: {error}")
    if not is_android():
        if psutil is None:
            print("[Betty] Bateria indisponível: instale o extra desktop com psutil.")
        return None

    data = _termux_battery()
    if data is None:
        print(
            "[Betty] Bateria indisponível: instale Termux:API e o pacote "
            "termux-api para habilitar essa consulta."
        )
        return None
    percentage = data.get("percentage")
    plugged = data.get("plugged")
    plugged_value = plugged.casefold() if isinstance(plugged, str) else ""
    return {
        "percent": percentage if isinstance(percentage, (int, float)) else None,
        "power_plugged": (
            plugged_value.startswith("plugged")
            if isinstance(plugged, str)
            else plugged if isinstance(plugged, bool) else None
        ),
    }


def has_battery() -> bool:
    return _battery() is not None


def get_battery() -> int | None:
    battery = _battery()
    if battery is None or battery["percent"] is None:
        return None
    return int(battery["percent"])


def get_plugged() -> bool | None:
    battery = _battery()
    if battery is None:
        return None
    return battery["power_plugged"]


def battery_check() -> str | None:
    battery = _battery()
    if battery is None or battery["percent"] is None or battery["power_plugged"] is None:
        return None
    percent = int(battery["percent"])
    plugged = battery["power_plugged"]

    if percent <= 15 and not plugged:
        return f"Francamente, a bateria está em {percent} por cento e caindo. Coloque para carregar agora mesmo, eu diria."
    if percent >= 80 and plugged:
        return f"A bateria já chegou a {percent} por cento. Tire do carregador antes que pegue fogo, eu diria."
    return None
