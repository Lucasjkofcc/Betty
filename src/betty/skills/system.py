import shutil
import time
from datetime import datetime
from pathlib import Path

from ..platform import is_android

try:
    import psutil
except ImportError:
    psutil = None


def _read_cpu_counters() -> tuple[int, int]:
    try:
        fields = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0].split()
        values = [int(value) for value in fields[1:]]
    except (OSError, IndexError, ValueError) as error:
        raise RuntimeError("Contadores de CPU indisponíveis neste dispositivo.") from error
    if len(values) < 4:
        raise RuntimeError("Contadores de CPU incompletos neste dispositivo.")
    total = sum(values)
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return total, idle


def _proc_cpu_percent(interval: float = 1.0) -> float:
    initial_total, initial_idle = _read_cpu_counters()
    time.sleep(interval)
    current_total, current_idle = _read_cpu_counters()
    elapsed_total = current_total - initial_total
    elapsed_idle = current_idle - initial_idle
    if elapsed_total <= 0:
        return 0.0
    return max(0.0, min(100.0, 100.0 * (elapsed_total - elapsed_idle) / elapsed_total))


def uptime_info():
    segundos = int(get_uptime_seconds())
    dias, resto = divmod(segundos, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, _ = divmod(resto, 60)
    partes = []
    if dias:
        partes.append(f"{dias} {'dia' if dias == 1 else 'dias'}")
    if horas:
        partes.append(f"{horas} {'hora' if horas == 1 else 'horas'}")
    if minutos:
        partes.append(f"{minutos} {'minuto' if minutos == 1 else 'minutos'}")
    return "O sistema está ligado há " + ", ".join(partes) + "."


def get_uptime_seconds() -> float:
    if psutil is not None:
        try:
            boot = datetime.fromtimestamp(psutil.boot_time())
            return (datetime.now() - boot).total_seconds()
        except (NotImplementedError, OSError):
            pass
    try:
        return float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
    except (OSError, IndexError, ValueError) as error:
        raise RuntimeError("Tempo de atividade indisponível neste dispositivo.") from error


def cpu_percent():
    if psutil is not None:
        try:
            return psutil.cpu_percent(interval=1)
        except (NotImplementedError, OSError):
            pass
    return _proc_cpu_percent()


def cpu_freq():
    if psutil is not None:
        try:
            frequency = psutil.cpu_freq()
            if frequency is not None:
                return frequency.current
        except (NotImplementedError, OSError):
            pass
    for filename in (
        "/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq",
        "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_cur_freq",
    ):
        try:
            return int(Path(filename).read_text(encoding="ascii").strip()) / 1000
        except (OSError, ValueError):
            continue
    return None


def cpu_info():
    usage = cpu_percent()
    freq = cpu_freq()
    if freq is None:
        return (
            f"CPU em {usage:.0f} por cento; frequência indisponível "
            "(o sistema não expõe o sensor)."
        )
    return f"CPU em {usage:.0f} por cento, frequência atual de {freq / 1000:.2f} gigahertz."


def cpu_check():
    usage = cpu_percent()
    if usage >= 90:
        return f"Sério que você está sobrecarregando a CPU até {usage:.0f} por cento? Que criatura imprudente, eu diria."
    return None


def _read_memory_info() -> tuple[int, int]:
    try:
        entries = {}
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            name, value = line.split(":", 1)
            parts = value.split()
            if parts:
                entries[name] = int(parts[0]) * 1024
    except (OSError, ValueError) as error:
        raise RuntimeError("Informações de memória indisponíveis neste dispositivo.") from error
    total = entries.get("MemTotal")
    available = entries.get("MemAvailable")
    if total is None:
        raise RuntimeError("O sistema não informou a memória total disponível.")
    if available is None:
        available = sum(
            entries.get(name, 0)
            for name in ("MemFree", "Buffers", "Cached", "SReclaimable")
        )
    return total - available, total


def _memory_info() -> tuple[int, int]:
    if psutil is not None:
        try:
            memory = psutil.virtual_memory()
            return memory.used, memory.total
        except (NotImplementedError, OSError):
            pass
    return _read_memory_info()


def ram_percent():
    used, total = _memory_info()
    return 100 * used / total if total else 0.0


def ram_info():
    used, total = _memory_info()
    used_gb = used / (1024 ** 3)
    total_gb = total / (1024 ** 3)
    return f"Estou usando {used_gb:.1f} de {total_gb:.1f} gigabytes de memória RAM."


def disk_info():
    if psutil is not None:
        try:
            disk = psutil.disk_usage("/")
        except (NotImplementedError, OSError):
            disk = None
    else:
        disk = None
    if disk is None:
        path = Path.home() if is_android() else Path("/")
        try:
            disk = shutil.disk_usage(path)
        except OSError as error:
            raise RuntimeError("Informações de armazenamento indisponíveis neste dispositivo.") from error
    used_gb = disk.used / (1024 ** 3)
    total_gb = disk.total / (1024 ** 3)
    return f"O armazenamento está com {used_gb:.1f} de {total_gb:.1f} gigabytes utilizados."


def temperatures():
    if psutil is not None:
        try:
            temps = psutil.sensors_temperatures()
            result = [
                f"{name}: {entry.current:.0f} graus"
                for name, entries in temps.items()
                for entry in entries
            ]
            if result:
                return ", ".join(result)
        except (NotImplementedError, OSError):
            pass
    readings = []
    for path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = float(path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            continue
        temperature = value / 1000 if abs(value) >= 1000 else value
        try:
            sensor = path.parent.joinpath("type").read_text(encoding="utf-8").strip()
        except OSError:
            sensor = path.parent.name
        readings.append(f"{sensor}: {temperature:.0f} graus")
    if readings:
        return ", ".join(readings)
    if is_android():
        return "Temperatura indisponível: o Android não expõe sensores térmicos para este aplicativo."
    return "Temperatura indisponível: o sistema não expõe sensores térmicos."
