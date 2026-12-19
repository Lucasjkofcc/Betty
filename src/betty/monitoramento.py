"""Histórico de saúde do computador: CPU, RAM, temperatura, bateria e monitores.

Uma amostra por minuto (configurável no gerenciador: ``health_history``),
guardada em SQLite por 7 dias. Leitura só de ``/proc`` e ``/sys``: custo
desprezível (uma leitura de arquivos por minuto).

Também gera o diagnóstico de lentidão e o relatório de saúde.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .platform import betty_data_dir

SAMPLE_SECONDS = 60.0
RETENTION_SECONDS = 7 * 24 * 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    at REAL PRIMARY KEY,
    cpu REAL, ram REAL, temp REAL, battery REAL, charging INTEGER, load1 REAL
);
"""


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


class _CpuMeter:
    def __init__(self):
        self.last = None

    def percent(self) -> float | None:
        line = (_read("/proc/stat") or "").splitlines()
        if not line:
            return None
        values = [int(v) for v in line[0].split()[1:]]
        idle, total = values[3] + (values[4] if len(values) > 4 else 0), sum(values)
        previous, self.last = self.last, (idle, total)
        if previous is None or total == previous[1]:
            return None
        return round(100.0 * (1 - (idle - previous[0]) / (total - previous[1])), 1)


def ram_percent() -> float | None:
    info = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        key, _, value = line.partition(":")
        info[key] = int(value.split()[0]) if value.split() else 0
    if not info.get("MemTotal"):
        return None
    return round(100.0 * (1 - info.get("MemAvailable", 0) / info["MemTotal"]), 1)


def max_temperature() -> float | None:
    temps = []
    for path in Path("/sys/class/hwmon").glob("hwmon*/temp*_input"):
        raw = _read(str(path))
        if raw and raw.lstrip("-").isdigit():
            value = int(raw) / 1000
            if 0 < value < 120:
                temps.append(value)
    return max(temps) if temps else None


def battery() -> tuple[float | None, bool | None]:
    for supply in Path("/sys/class/power_supply").glob("BAT*"):
        capacity = _read(str(supply / "capacity"))
        status = _read(str(supply / "status")) or ""
        if capacity and capacity.isdigit():
            return float(capacity), status in ("Charging", "Full")
    return None, None


def load_average() -> float | None:
    raw = _read("/proc/loadavg")
    return float(raw.split()[0]) if raw else None


class HealthHistory:
    def __init__(self, path: Path | str | None = None, clock=time.time):
        self.path = Path(path) if path else betty_data_dir() / "saude.sqlite3"
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()
        self.clock = clock
        self.cpu = _CpuMeter()
        self.cpu.percent()
        self._monitors: list[str] | None = None
        self.on_monitor_change = None

    def record(self, *, cpu=None, ram=None, temp=None, battery_pct=None, charging=None, load1=None):
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self.clock(), cpu, ram, temp, battery_pct,
                 None if charging is None else int(charging), load1),
            )
            self._db.execute("DELETE FROM samples WHERE at < ?", (self.clock() - RETENTION_SECONDS,))

    def sample(self):
        bat, charging = battery()
        self.record(cpu=self.cpu.percent(), ram=ram_percent(), temp=max_temperature(),
                    battery_pct=bat, charging=charging, load1=load_average())
        self._check_monitors()

    def _check_monitors(self):
        from .sistema_operacional import monitors

        current = monitors()
        if self._monitors is not None and current != self._monitors and self.on_monitor_change:
            self.on_monitor_change(self._monitors, current)
        self._monitors = current

    def run(self, stop_event: threading.Event):
        from . import features

        while not stop_event.is_set():
            if features.should_run("health_history"):
                try:
                    self.sample()
                except Exception as error:
                    print(f"[Betty Saúde] Falha ao amostrar: {error}")
            stop_event.wait(features.interval("health_history", SAMPLE_SECONDS) or SAMPLE_SECONDS)

    def summary(self, hours: float = 24) -> dict:
        since = self.clock() - hours * 3600
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*), AVG(cpu), MAX(cpu), AVG(ram), MAX(ram), AVG(temp), MAX(temp),"
                " MIN(battery), MAX(battery) FROM samples WHERE at >= ?", (since,)
            ).fetchone()
            first_bat = self._db.execute(
                "SELECT at, battery FROM samples WHERE at >= ? AND battery IS NOT NULL"
                " AND charging = 0 ORDER BY at LIMIT 1", (since,)).fetchone()
            last_bat = self._db.execute(
                "SELECT at, battery FROM samples WHERE at >= ? AND battery IS NOT NULL"
                " AND charging = 0 ORDER BY at DESC LIMIT 1", (since,)).fetchone()
        keys = ("amostras", "cpu_media", "cpu_max", "ram_media", "ram_max",
                "temp_media", "temp_max", "bateria_min", "bateria_max")
        data = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in zip(keys, row)}
        if first_bat and last_bat and last_bat[0] - first_bat[0] > 600:
            horas = (last_bat[0] - first_bat[0]) / 3600
            data["bateria_por_hora"] = round((first_bat[1] - last_bat[1]) / horas, 1)
        return data


def diagnose_slowness(*, top=None, ram=ram_percent, temp=max_temperature, load=load_average,
                      cpus=None) -> list[str]:
    """Causas prováveis de lentidão agora, em ordem de gravidade."""
    import os

    from .sistema_operacional import stuck_processes, top_processes

    cpus = cpus or os.cpu_count() or 1
    achados = []
    ram_now = ram()
    if ram_now is not None and ram_now >= 90:
        achados.append(f"RAM quase cheia ({ram_now:.0f}%): o sistema pode estar usando swap.")
    temp_now = temp()
    if temp_now is not None and temp_now >= 90:
        achados.append(f"Temperatura alta ({temp_now:.0f}°C): pode haver redução de desempenho térmica.")
    load_now = load()
    if load_now is not None and load_now > cpus * 1.5:
        achados.append(f"Carga alta ({load_now:.1f} para {cpus} núcleos).")
    by_cpu, by_ram = (top or top_processes)(3)
    pesados = [f"{info.name} ({pct:.0f}% CPU)" for info, pct in by_cpu if pct >= 50]
    if pesados:
        achados.append("Processos pesados: " + ", ".join(pesados) + ".")
    if by_ram and by_ram[0].rss_mb > 2048:
        achados.append(f"{by_ram[0].name} está usando {by_ram[0].rss_mb / 1024:.1f} GiB de RAM.")
    try:
        presos = stuck_processes(samples=1)
    except Exception:
        presos = []
    if presos:
        achados.append("Processos presos/zumbis: " + ", ".join(p.name for p in presos[:5]) + ".")
    return achados or ["Não encontrei uma causa clara de lentidão agora."]


def health_report(history: HealthHistory | None = None) -> str:
    history = history or get_history()
    s = history.summary(24)
    partes = []
    if s.get("amostras"):
        partes.append(f"Últimas 24 h ({s['amostras']} amostras): CPU média {s['cpu_media']}% "
                      f"(máx. {s['cpu_max']}%), RAM média {s['ram_media']}% (máx. {s['ram_max']}%)")
        if s.get("temp_max") is not None:
            partes.append(f"temperatura máx. {s['temp_max']}°C")
        if s.get("bateria_por_hora") is not None:
            partes.append(f"bateria caindo ~{s['bateria_por_hora']}% por hora")
    else:
        partes.append("Ainda não há histórico (a coleta é de uma amostra por minuto)")
    partes.append("Agora: " + " ".join(diagnose_slowness()))
    return "; ".join(partes)


_history: HealthHistory | None = None
_history_lock = threading.Lock()


def get_history() -> HealthHistory:
    global _history
    with _history_lock:
        if _history is None:
            _history = HealthHistory()
        return _history
