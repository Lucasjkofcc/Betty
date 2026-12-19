"""``betty profile``: mede o consumo real da Betty por cenário e por funcionalidade.

Modos:
- ``scenarios`` (padrão): sobe processos isolados com grupos de funcionalidades
  e mede cada um por poucos segundos (A mínimo, B padrão, C incremental, D perfis);
- ``live``: mede uma Betty já em execução e o Ollama, com CPU por thread;
- ``bench``: microbenchmarks de YuNet, Vosk e Firefox.

Interrompe sozinho se a temperatura subir demais, houver throttling, a memória
disponível ficar baixa ou o swap crescer. Nunca usa sudo nem altera o sistema.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from . import sampler
from .guard import SafetyGuard
from .sampler import SafetyAbort

DEFAULT_FEATURES = [
    "core", "attention", "reminders", "input_activity", "typing", "app_index",
    "resource_monitor", "ollama_health", "battery", "facial_check", "memory_store",
]
INCREMENTAL = [f for f in DEFAULT_FEATURES if f != "core"] + ["discord_import"]
COOLDOWN_SECONDS = 2.0


def run_harness(features: list[str], seconds: float, guard: SafetyGuard) -> dict:
    with tempfile.TemporaryDirectory(prefix="betty-profile-") as tmp:
        env = {
            **os.environ,
            "BETTY_DATA_DIR": str(Path(tmp) / "data"),
            "BETTY_DISCORD_TOKEN": "",
            "BETTY_AUTONOMY_ENABLED": "0",
            "PYTHONUNBUFFERED": "1",
        }
        launched = time.monotonic()
        process = subprocess.Popen(
            [sys.executable, "-m", "betty.diagnostics.harness",
             "--features", ",".join(features), "--seconds", str(seconds + 5)],
            cwd=tmp, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        ready_line = ""
        early_output = []
        while True:
            line = process.stdout.readline()
            if not line or line.startswith("READY"):
                ready_line = line
                break
            early_output.append(line.strip())
        startup = time.monotonic() - launched
        failed = []
        notes = []
        try:
            if not ready_line.startswith("READY"):
                return {"features": features, "error": (ready_line + process.stderr.read())[-800:]}
            import_seconds = float(ready_line.split()[1])
            time.sleep(0.5)  # deixa as threads iniciarem
            result = sampler.measure_pid(process.pid, seconds, guard=guard)
        finally:
            process.terminate()
            try:
                out, err = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                out, err = process.communicate()
            failed = [line[7:] for line in out.splitlines() if line.startswith("FAILED ")]
            notes = [line for line in early_output if line][:6]
        return {
            "features": features,
            "startup_seconds": round(startup, 2),
            "init_seconds": round(import_seconds, 3),
            "failed": failed,
            "notes": notes,
            "result": asdict(result) if result else None,
        }


def run_scenarios(seconds: float = 15.0, *, profiles: dict[str, list[str]] | None = None,
                  only: list[str] | None = None, log=print) -> dict:
    guard = SafetyGuard.start()
    report = {"system": sampler.system_snapshot(), "seconds": seconds, "scenarios": {}, "incremental": {}}
    plan: list[tuple[str, str, list[str]]] = [
        ("scenarios", "A. mínimo", ["core"]),
        ("scenarios", "B. padrão (serviços de fundo medíveis)", DEFAULT_FEATURES),
    ]
    plan += [("incremental", name, ["core", name]) for name in INCREMENTAL]
    for name, features in (profiles or {}).items():
        plan.append(("scenarios", f"D. perfil {name}", features))
    if only:
        plan = [item for item in plan if any(o in item[1] for o in only)]
    try:
        for section, label, features in plan:
            reason = guard.check()
            if reason:
                raise SafetyAbort(reason)
            log(f"  medindo {label} ({seconds:.0f}s)…")
            report[section][label] = run_harness(features, seconds, guard)
            time.sleep(COOLDOWN_SECONDS)
    except SafetyAbort as abort:
        report["aborted"] = str(abort)
        log(f"  INTERROMPIDO por segurança: {abort}")
    base = report["scenarios"].get("A. mínimo", {}).get("result")
    if base:
        for entry in report["incremental"].values():
            result = entry.get("result")
            if result:
                entry["delta"] = {
                    "cpu_percent": round(result["cpu_percent_avg"] - base["cpu_percent_avg"], 2),
                    "rss_mb": round(result["rss_peak_mb"] - base["rss_peak_mb"], 1),
                    "threads": result["threads_peak"] - base["threads_peak"],
                    "wakeups_per_sec": round(result["wakeups_per_sec"] - base["wakeups_per_sec"], 1),
                }
    report["system_after"] = sampler.system_snapshot()
    return report


def run_live(seconds: float = 30.0, pid: int | None = None, log=print) -> dict:
    guard = SafetyGuard.start()
    pids = [pid] if pid else sampler.find_betty_pids()
    report = {"system": sampler.system_snapshot(), "seconds": seconds, "betty": {}, "ollama": {}}
    if not pids:
        report["error"] = "nenhum processo da Betty encontrado (inicie a Betty ou use --pid)"
        return report
    betty_pid = pids[0]
    ollama_pids = sampler.find_ollama_pids()
    gpu_before = sampler.gpu_process_memory()
    log(f"  medindo Betty (PID {betty_pid}) e {len(ollama_pids)} processo(s) do Ollama por {seconds:.0f}s…")
    import threading

    ollama_results: dict[int, object] = {}

    def measure_ollama(p):
        try:
            ollama_results[p] = sampler.measure_pid(p, seconds, include_children=False)
        except Exception:
            ollama_results[p] = None

    threads = [threading.Thread(target=measure_ollama, args=(p,)) for p in ollama_pids]
    for thread in threads:
        thread.start()
    try:
        result = sampler.measure_pid(betty_pid, seconds, guard=guard)
    except SafetyAbort as abort:
        report["aborted"] = str(abort)
        result = None
    for thread in threads:
        thread.join()
    report["betty"] = {"pid": betty_pid, "result": asdict(result) if result else None}
    report["ollama"] = {
        str(p): asdict(r) if r else None for p, r in ollama_results.items()
    }
    report["gpu_process_mb"] = {str(k): v for k, v in (gpu_before or sampler.gpu_process_memory()).items()}
    report["system_after"] = sampler.system_snapshot()
    return report


def run_bench(names: list[str] | None = None, log=print) -> dict:
    from .bench import BENCHES

    guard = SafetyGuard.start()
    results = {}
    for name, func in BENCHES.items():
        if names and name not in names:
            continue
        reason = guard.check()
        if reason:
            results["aborted"] = reason
            break
        log(f"  benchmark {name}…")
        try:
            results[name] = func()
        except Exception as error:
            results[name] = {"status": "erro", "detail": f"{type(error).__name__}: {error}"}
        time.sleep(COOLDOWN_SECONDS)
    return results


# -- relatório -----------------------------------------------------------------

def _fmt_row(label: str, entry: dict) -> str:
    result = entry.get("result")
    if not result:
        return f"| {label} | erro: {(entry.get('error') or '?')[:60]} | | | | | |"
    delta = entry.get("delta")
    cpu = f"{result['cpu_percent_avg']:.2f}"
    if delta:
        cpu += f" (Δ {delta['cpu_percent']:+.2f})"
    rss = f"{result['rss_peak_mb']:.0f}"
    if delta:
        rss += f" (Δ {delta['rss_mb']:+.0f})"
    return (
        f"| {label} | {cpu} | {rss} | {result['threads_peak']} | "
        f"{result['wakeups_per_sec']:.1f} | {entry.get('init_seconds', 0):.2f} | "
        f"{', '.join(entry.get('failed') or []) or '—'} |"
    )


def render_markdown(report: dict) -> str:
    system = report.get("system", {})
    lines = [
        "# Diagnóstico de consumo da Betty",
        "",
        f"- Máquina: {system.get('product')} — {system.get('cpu_model')} ({system.get('logical_cpus')} threads)",
        f"- RAM: {(system.get('mem_total') or 0) / 2**30:.1f} GiB, disponível "
        f"{(system.get('mem_available') or 0) / 2**30:.1f} GiB; swap usado "
        f"{(system.get('swap_used') or 0) / 2**20:.0f} MiB",
        f"- Temperaturas: {', '.join(f'{k} {v:.0f}°C' for k, v in system.get('temperatures', {}).items()) or 'indisponíveis'}",
        f"- Throttling: {'contadores disponíveis' if system.get('throttle_counts') else 'contadores não expostos por este CPU/kernel'}",
        "",
        "CPU em % de **um** núcleo (100 = um núcleo inteiro). RSS em MiB. "
        "Despertares = trocas de contexto voluntárias por segundo.",
        "",
    ]
    if report.get("scenarios") or report.get("incremental"):
        lines += ["| Cenário | CPU % | RSS MiB | Threads | Despertares/s | Init s | Falhas |",
                  "|---|---|---|---|---|---|---|"]
        for label, entry in report.get("scenarios", {}).items():
            lines.append(_fmt_row(label, entry))
        for label, entry in report.get("incremental", {}).items():
            lines.append(_fmt_row(f"C. mínimo + {label}", entry))
        lines.append("")
    if report.get("betty"):
        result = (report["betty"] or {}).get("result")
        if result:
            lines += [f"## Betty em execução (PID {report['betty']['pid']})", "",
                      f"- CPU média {result['cpu_percent_avg']}%, pico {result['cpu_percent_peak']}%",
                      f"- RSS {result['rss_peak_mb']} MiB, PSS {result['pss_peak_mb']} MiB, threads {result['threads_peak']}",
                      f"- Processos filhos: {result['children_rss_peak_mb']} MiB, CPU {result['children_cpu_avg']}%",
                      "", "| Thread | CPU % |", "|---|---|"]
            lines += [f"| {name} | {cpu} |" for name, cpu in result["per_thread_cpu"].items()]
            lines.append("")
        for pid, result in (report.get("ollama") or {}).items():
            if result:
                lines.append(f"- Ollama PID {pid}: CPU {result['cpu_percent_avg']}%, RSS {result['rss_peak_mb']} MiB")
    for name, result in (report.get("bench") or {}).items():
        lines.append(f"- Benchmark {name}: {json.dumps(result, ensure_ascii=False)}")
    if report.get("aborted"):
        lines += ["", f"**Teste interrompido por segurança:** {report['aborted']}"]
    return "\n".join(lines) + "\n"


def save_report(report: dict, name: str) -> Path:
    from ..platform import betty_data_dir

    directory = betty_data_dir() / "diagnostics"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    json_path = directory / f"{name}-{stamp}.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (directory / f"{name}-{stamp}.md").write_text(render_markdown(report), encoding="utf-8")
    return json_path
