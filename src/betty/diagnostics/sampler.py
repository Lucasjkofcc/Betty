"""Amostragem de processos e threads via /proc (sem psutil, sem sudo).

Tudo aqui é leitura passiva: nada altera o sistema.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

PROC = Path("/proc")
CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


def _read(path: Path) -> str | None:
    try:
        return path.read_text()
    except OSError:
        return None


def _stat_fields(text: str) -> list[str]:
    # comm pode conter espaços/parênteses: separa depois do último ')'
    end = text.rfind(")")
    return text[end + 2:].split()


@dataclass
class ProcSample:
    pid: int
    comm: str
    cpu_ticks: int
    rss_bytes: int
    threads: int
    voluntary_switches: int
    involuntary_switches: int
    pss_bytes: int | None = None
    swap_bytes: int | None = None


def sample_process(pid: int, *, with_pss: bool = True) -> ProcSample | None:
    base = PROC / str(pid)
    stat = _read(base / "stat")
    if stat is None:
        return None
    fields = _stat_fields(stat)
    comm = (_read(base / "comm") or "?").strip()
    utime, stime = int(fields[11]), int(fields[12])
    threads = int(fields[17])
    rss_pages = int(fields[21])
    vol = invol = 0
    # /proc/<pid>/status só conta a thread principal: soma todas as threads.
    try:
        tids = os.listdir(base / "task")
    except OSError:
        tids = []
    for tid in tids:
        status = _read(base / "task" / tid / "status") or ""
        for line in status.splitlines():
            if line.startswith("voluntary_ctxt_switches:"):
                vol += int(line.split()[1])
            elif line.startswith("nonvoluntary_ctxt_switches:"):
                invol += int(line.split()[1])
    pss = swap = None
    if with_pss:
        rollup = _read(base / "smaps_rollup")
        if rollup:
            for line in rollup.splitlines():
                if line.startswith("Pss:"):
                    pss = int(line.split()[1]) * 1024
                elif line.startswith("Swap:"):
                    swap = int(line.split()[1]) * 1024
    return ProcSample(pid, comm, utime + stime, rss_pages * PAGE_SIZE, threads, vol, invol, pss, swap)


def thread_ticks(pid: int) -> dict[str, int]:
    """CPU acumulada por nome de thread (threads com o mesmo nome são somadas)."""
    totals: dict[str, int] = {}
    try:
        tids = os.listdir(PROC / str(pid) / "task")
    except OSError:
        return totals
    for tid in tids:
        base = PROC / str(pid) / "task" / tid
        stat = _read(base / "stat")
        comm = (_read(base / "comm") or "?").strip()
        if stat is None:
            continue
        fields = _stat_fields(stat)
        totals[comm] = totals.get(comm, 0) + int(fields[11]) + int(fields[12])
    return totals


def children(pid: int) -> list[int]:
    """Descendentes diretos e indiretos (ex.: Firefox, geckodriver, tesseract)."""
    result = []
    stack = [pid]
    while stack:
        current = stack.pop()
        text = _read(PROC / str(current) / "task" / str(current) / "children") or ""
        for child in text.split():
            result.append(int(child))
            stack.append(int(child))
    return result


def find_processes(pattern: str) -> list[int]:
    regex = re.compile(pattern)
    pids = []
    for entry in PROC.iterdir():
        if not entry.name.isdigit():
            continue
        comm = (_read(entry / "comm") or "").strip()
        cmdline = (_read(entry / "cmdline") or "").replace("\0", " ")
        if regex.search(comm) or regex.search(cmdline):
            pids.append(int(entry.name))
    return pids


def find_betty_pids() -> list[int]:
    own = os.getpid()
    pids = []
    for pid in find_processes(r"(?:^|[/ ])betty(?:\s|$)|betty\.main|betty/main\.py"):
        if pid == own:
            continue
        cmdline = (_read(PROC / str(pid) / "cmdline") or "").replace("\0", " ")
        if "python" in cmdline or cmdline.strip().endswith("betty") or "/betty " in cmdline:
            if " profile" in cmdline or " doctor" in cmdline:
                continue
            pids.append(pid)
    return pids


def find_ollama_pids() -> list[int]:
    return [pid for pid in find_processes(r"^ollama") if pid != os.getpid()]


# -- sistema -------------------------------------------------------------------

def meminfo() -> dict[str, int]:
    info = {}
    for line in (_read(PROC / "meminfo") or "").splitlines():
        key, _, value = line.partition(":")
        parts = value.split()
        if parts:
            info[key] = int(parts[0]) * 1024
    return info


def cpu_total_ticks() -> tuple[int, int]:
    """(ocioso, total) somados em todos os núcleos."""
    line = (_read(PROC / "stat") or "cpu 0 0 0 0").splitlines()[0]
    values = [int(v) for v in line.split()[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return idle, sum(values)


def temperatures() -> dict[str, float]:
    temps: dict[str, float] = {}
    for hwmon in Path("/sys/class/hwmon").glob("hwmon*"):
        name = (_read(hwmon / "name") or hwmon.name).strip()
        for sensor in hwmon.glob("temp*_input"):
            raw = _read(sensor)
            if not raw:
                continue
            label = (_read(sensor.with_name(sensor.name.replace("_input", "_label"))) or sensor.name).strip()
            try:
                temps[f"{name}/{label}"] = int(raw) / 1000.0
            except ValueError:
                continue
    return temps


def throttle_counts() -> dict[str, int]:
    """Contadores de throttling térmico (Intel). Vazio quando o kernel não expõe."""
    counts = {}
    for path in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/thermal_throttle/*_throttle_count"):
        raw = _read(path)
        if raw:
            counts[f"{path.parent.parent.name}/{path.name}"] = int(raw)
    return counts


def gpu_snapshot() -> list[dict]:
    """GPU NVIDIA via nvidia-smi (somente leitura). Vazio sem driver/ferramenta."""
    if not shutil.which("nvidia-smi"):
        return []
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in output.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 5:
            gpus.append({"name": parts[0], "util_percent": _num(parts[1]),
                         "mem_used_mb": _num(parts[2]), "mem_total_mb": _num(parts[3]),
                         "temp_c": _num(parts[4])})
    return gpus


def gpu_process_memory() -> dict[int, float]:
    """Memória de GPU por PID (MiB), quando o driver informa."""
    if not shutil.which("nvidia-smi"):
        return {}
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    result = {}
    for line in output.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2 and parts[0].isdigit():
            result[int(parts[0])] = _num(parts[1]) or 0.0
    return result


def _num(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def cpu_model() -> str:
    for line in (_read(PROC / "cpuinfo") or "").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "?"


def system_snapshot() -> dict:
    mem = meminfo()
    return {
        "cpu_model": cpu_model(),
        "logical_cpus": os.cpu_count(),
        "mem_total": mem.get("MemTotal"),
        "mem_available": mem.get("MemAvailable"),
        "swap_total": mem.get("SwapTotal"),
        "swap_used": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)),
        "loadavg": (_read(PROC / "loadavg") or "").split()[:3],
        "temperatures": temperatures(),
        "throttle_counts": throttle_counts(),
        "gpus": gpu_snapshot(),
        "product": (_read(Path("/sys/class/dmi/id/product_name")) or "?").strip(),
    }


# -- janela de medição -----------------------------------------------------------

@dataclass
class WindowResult:
    seconds: float
    cpu_percent_avg: float          # % de UM núcleo (100 = um núcleo inteiro)
    cpu_percent_peak: float
    rss_avg_mb: float
    rss_peak_mb: float
    pss_peak_mb: float | None
    threads_peak: int
    wakeups_per_sec: float          # trocas de contexto voluntárias/s (proxy de "acordar")
    per_thread_cpu: dict[str, float] = field(default_factory=dict)  # % de um núcleo
    children_rss_peak_mb: float = 0.0
    children_cpu_avg: float = 0.0
    samples: int = 0


def measure_pid(pid: int, seconds: float, *, interval: float = 1.0, guard=None,
                include_children: bool = True) -> WindowResult | None:
    first = sample_process(pid)
    if first is None:
        return None
    first_threads = thread_ticks(pid)
    child_first = {c: s for c in children(pid) if (s := sample_process(c, with_pss=False))}
    start = time.monotonic()
    previous = first
    previous_t = start
    cpu_samples, rss_samples = [], []
    pss_peak = first.pss_bytes
    threads_peak = first.threads
    child_rss_peak = 0
    last = first
    while time.monotonic() - start < seconds:
        time.sleep(interval)
        current = sample_process(pid)
        if current is None:
            break
        now = time.monotonic()
        elapsed = now - previous_t
        cpu_samples.append(100.0 * (current.cpu_ticks - previous.cpu_ticks) / CLK_TCK / elapsed)
        rss_samples.append(current.rss_bytes)
        if current.pss_bytes is not None:
            pss_peak = max(pss_peak or 0, current.pss_bytes)
        threads_peak = max(threads_peak, current.threads)
        if include_children:
            child_rss = sum(s.rss_bytes for c in children(pid) if (s := sample_process(c, with_pss=False)))
            child_rss_peak = max(child_rss_peak, child_rss)
        previous, previous_t, last = current, now, current
        if guard is not None:
            reason = guard.check()
            if reason:
                raise SafetyAbort(reason)
    total = time.monotonic() - start
    end_threads = thread_ticks(pid)
    per_thread = {
        name: round(100.0 * (ticks - first_threads.get(name, 0)) / CLK_TCK / total, 2)
        for name, ticks in end_threads.items()
    }
    child_cpu = 0.0
    if include_children:
        ticks = 0
        for c in children(pid):
            s = sample_process(c, with_pss=False)
            if s:
                ticks += s.cpu_ticks - (child_first[c].cpu_ticks if c in child_first else 0)
        child_cpu = 100.0 * ticks / CLK_TCK / total
    mb = 1024 * 1024
    return WindowResult(
        seconds=round(total, 1),
        cpu_percent_avg=round(100.0 * (last.cpu_ticks - first.cpu_ticks) / CLK_TCK / total, 2),
        cpu_percent_peak=round(max(cpu_samples, default=0.0), 1),
        rss_avg_mb=round(sum(rss_samples) / len(rss_samples) / mb, 1) if rss_samples else round(first.rss_bytes / mb, 1),
        rss_peak_mb=round(max(rss_samples + [first.rss_bytes]) / mb, 1),
        pss_peak_mb=round(pss_peak / mb, 1) if pss_peak else None,
        threads_peak=threads_peak,
        wakeups_per_sec=round((last.voluntary_switches - first.voluntary_switches) / total, 1),
        per_thread_cpu={k: v for k, v in sorted(per_thread.items(), key=lambda i: -i[1]) if v > 0},
        children_rss_peak_mb=round(child_rss_peak / mb, 1),
        children_cpu_avg=round(child_cpu, 2),
        samples=len(cpu_samples),
    )


class SafetyAbort(RuntimeError):
    pass
