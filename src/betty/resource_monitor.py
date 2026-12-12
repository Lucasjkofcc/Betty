import os
import threading
import time
from typing import Callable
from pathlib import Path

from .platform import betty_data_dir


class ResourceMonitor:
    def __init__(
        self,
        *,
        announce: Callable[[str], None] | None = None,
        shutdown: Callable[[str], None] | None = None,
    ) -> None:
        self.announce = announce
        self.shutdown = shutdown
        self.stop_event = threading.Event()
        self._state_lock = threading.RLock()
        self.enabled = os.environ.get(
            "BETTY_RESOURCE_PROTECTION", "1"
        ).casefold() not in {"0", "false", "off", "no"}
        self.check_interval = max(
            1.0, float(os.environ.get("BETTY_RESOURCE_CHECK_SECONDS", "5"))
        )
        self.warning_seconds = max(
            1.0, float(os.environ.get("BETTY_RESOURCE_CRITICAL_SECONDS", "30"))
        )
        self.alert_seconds = min(
            self.warning_seconds,
            max(0.0, float(os.environ.get("BETTY_RESOURCE_ALERT_SECONDS", "10"))),
        )
        self.hysteresis_percent = max(
            0.0, float(os.environ.get("BETTY_RESOURCE_HYSTERESIS_PERCENT", "5"))
        )
        self.recovery_cooldown = max(
            0.0, float(os.environ.get("BETTY_RESOURCE_RECOVERY_SECONDS", "60"))
        )
        self.memory_hysteresis_mb = max(
            0.0, float(os.environ.get("BETTY_RAM_AVAILABLE_HYSTERESIS_MB", "250"))
        )
        self.limits = {
            "cpu_global": float(os.environ.get("BETTY_CPU_GLOBAL_LIMIT", "90")),
            "ram_global": float(os.environ.get("BETTY_RAM_GLOBAL_LIMIT", "90")),
            "ram_betty": float(os.environ.get("BETTY_RAM_BETTY_LIMIT_PERCENT", "40")),
            "cpu_betty": float(os.environ.get("BETTY_CPU_BETTY_LIMIT", "85")),
        }
        self.minimum_available_mb = float(
            os.environ.get("BETTY_RAM_AVAILABLE_MIN_MB", "500")
        )
        self._psutil = None
        self.available = False
        self.error = None
        self.last = {}
        self._active_incidents: dict[str, float] = {}
        self._alerted_incidents: set[str] = set()
        self._cooldown_until = 0.0
        self._shutdown_started = threading.Event()
        self._process = None
        self._process_cpu_sample: tuple[float, float, float] | None = None
        self.thread = None
        try:
            import psutil

            self._psutil = psutil
            self._process = psutil.Process()
            psutil.cpu_percent(None)
            psutil.virtual_memory()
            self._process.cpu_times()
            self.available = True
        except ImportError:
            self.error = (
                "psutil não está instalado; monitoramento de recursos indisponível."
            )
        except (OSError, RuntimeError) as error:
            self.error = (
                f"Não foi possível iniciar o monitoramento de recursos: {error}"
            )
        except self._psutil.Error as error:
            self.error = (
                f"Não foi possível iniciar o monitoramento de recursos: {error}"
            )

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        if not self.available:
            return
        self.thread = threading.Thread(
            target=self._loop,
            name="betty-resource-monitor",
            daemon=True,
        )
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def set_enabled(self, enabled: bool) -> None:
        with self._state_lock:
            if self.enabled == enabled:
                return
            self.enabled = enabled
            self._active_incidents.clear()
            self._cooldown_until = time.monotonic() + self.recovery_cooldown

    def status(self) -> dict:
        with self._state_lock:
            return {
                "available": self.available,
                "enabled": self.enabled,
                "error": self.error,
                "interval_seconds": self.check_interval,
                "critical_seconds": self.warning_seconds,
                "alert_seconds": self.alert_seconds,
                "recovery_seconds": self.recovery_cooldown,
                "limits": dict(self.limits),
                "last": dict(self.last),
                "active_incidents": {
                    resource: max(0.0, time.monotonic() - started)
                    for resource, started in self._active_incidents.items()
                },
            }

    def _read_once(self) -> dict:
        psutil = self._psutil
        process = self._process
        global_memory = psutil.virtual_memory()
        process_memory = process.memory_info().rss
        process_memory_percent = (process_memory / max(global_memory.total, 1)) * 100
        wall_now = time.monotonic()
        monitor_cpu_now = time.thread_time()
        process_cpu_now = sum(process.cpu_times()[:2])
        process_cpu_percent = self._normalized_process_cpu(
            wall_now,
            process_cpu_now,
            monitor_cpu_now,
            psutil.cpu_count(logical=True) or 1,
        )
        return {
            "cpu_global": psutil.cpu_percent(None),
            "ram_global": float(global_memory.percent),
            "ram_available_mb": float(global_memory.available) / (1024 * 1024),
            "ram_betty_percent": process_memory_percent,
            "ram_betty_mb": float(process_memory) / (1024 * 1024),
            "cpu_betty": process_cpu_percent,
        }

    def _normalized_process_cpu(
        self,
        wall_now: float,
        process_cpu_now: float,
        monitor_cpu_now: float,
        logical_cpu_count: int,
    ) -> float:
        sample = self._process_cpu_sample
        self._process_cpu_sample = (
            wall_now,
            process_cpu_now,
            monitor_cpu_now,
        )
        if sample is None:
            return 0.0
        wall_before, process_before, monitor_before = sample
        elapsed = max(wall_now - wall_before, 0.001)
        process_delta = process_cpu_now - process_before
        monitor_delta = max(0.0, monitor_cpu_now - monitor_before)
        return (
            max(
                0.0,
                process_delta - monitor_delta,
            )
            / elapsed
            / max(logical_cpu_count, 1)
            * 100
        )

    def _critical_resources(self, values: dict) -> dict[str, tuple[float, float]]:
        return {
            "CPU global": (values["cpu_global"], self.limits["cpu_global"]),
            "CPU da Betty": (values["cpu_betty"], self.limits["cpu_betty"]),
            "RAM global": (values["ram_global"], self.limits["ram_global"]),
            "RAM da Betty": (
                values["ram_betty_percent"],
                self.limits["ram_betty"],
            ),
            "Memória disponível": (
                self.minimum_available_mb - values["ram_available_mb"],
                0.0,
            ),
        }

    def _is_over_limit(self, resource: str, values: dict) -> bool:
        if resource == "Memória disponível":
            return values["ram_available_mb"] < self.minimum_available_mb
        value, limit = self._critical_resources(values)[resource]
        return value >= limit

    def _is_recovered(self, resource: str, values: dict) -> bool:
        if resource == "Memória disponível":
            return values["ram_available_mb"] >= (
                self.minimum_available_mb + self.memory_hysteresis_mb
            )
        value, limit = self._critical_resources(values)[resource]
        return value <= limit - self.hysteresis_percent

    def _warn(self, resource: str, value: float, limit: float) -> None:
        if resource == "Memória disponível":
            message = (
                f"A memória disponível está em "
                f"{self.last.get('ram_available_mb', 0):.0f} MB, abaixo do limite "
                f"de {self.minimum_available_mb:.0f} MB."
            )
        else:
            message = f"{resource} em {value:.1f}%, limite de {limit:.1f}%."
        print(f"[Betty] ALERTA DE RECURSOS — {message}")
        from .app_logging import log_event

        log_event(
            "resource_limit_alert",
            level=15,
            resource=resource,
            value=round(value, 1),
            limit=round(limit, 1),
        )
        if self.announce:
            try:
                self.announce(message)
            except Exception as error:
                print(
                    "[Betty] O alerta por voz falhou; a mensagem continua "
                    f"disponível no terminal: {error}"
                )

    def _record(
        self, event: str, resource: str = "", values: dict | None = None
    ) -> None:
        try:
            path = betty_data_dir() / "resource-monitor.log"
            parts = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), event]
            if resource:
                parts.append(resource)
            if values:
                parts.append(
                    "CPU_global={cpu_global:.1f}% RAM_global={ram_global:.1f}% "
                    "RAM_Betty={ram_betty_percent:.1f}% CPU_Betty={cpu_betty:.1f}% "
                    "RAM_disponivel={ram_available_mb:.0f}MB".format(**values)
                )
            with path.open("a", encoding="utf-8") as file:
                file.write(" | ".join(parts) + "\n")
        except OSError:
            pass

    def record_shutdown_result(self, sync_stopped: bool) -> None:
        self._record(
            "encerramento_concluido"
            if sync_stopped
            else "encerramento_com_sincronizador_ativo"
        )

    def evaluate(self, values: dict) -> str | None:
        with self._state_lock:
            return self._evaluate_locked(values)

    def _evaluate_locked(self, values: dict) -> str | None:
        self.last = dict(values)
        if not self.enabled:
            if self._active_incidents:
                self._active_incidents.clear()
                self._alerted_incidents.clear()
                self._cooldown_until = time.monotonic() + self.recovery_cooldown
            return None

        now = time.monotonic()
        for resource in tuple(self._active_incidents):
            if self._is_recovered(resource, values):
                duration = now - self._active_incidents.pop(resource)
                self._record(
                    f"incidente_recuperado_duracao={duration:.1f}s",
                    resource,
                    values,
                )
                self._cooldown_until = now + self.recovery_cooldown

        for resource, (value, limit) in self._critical_resources(values).items():
            if resource in self._active_incidents or (
                self._cooldown_until > 0 and now <= self._cooldown_until
            ):
                continue
            if self._is_over_limit(resource, values):
                self._active_incidents[resource] = now
                if now >= self._cooldown_until:
                    self._alerted_incidents.discard(resource)
                self._record("limite_ultrapassado", resource, values)

        for resource, started in tuple(self._active_incidents.items()):
            duration = now - started
            if (
                duration >= self.alert_seconds
                and resource not in self._alerted_incidents
            ):
                value, limit = self._critical_resources(values)[resource]
                self._warn(resource, value, limit)
                self._record(f"alerta_duracao={duration:.1f}s", resource, values)
                self._alerted_incidents.add(resource)

            if duration >= self.warning_seconds and not self._shutdown_started.is_set():
                self._record(
                    f"encerramento_solicitado_duracao={duration:.1f}s",
                    resource,
                    values,
                )
                self._shutdown_started.set()
                if self.shutdown:
                    self.shutdown(f"Consumo crítico contínuo de {resource}")
                return resource
        return next(iter(self._active_incidents), None)

    def _loop(self) -> None:
        while not self.stop_event.wait(self.check_interval):
            try:
                values = self._read_once()
            except (OSError, RuntimeError) as error:
                self.error = f"Falha na verificação de recursos: {error}"
                continue
            except self._psutil.Error as error:
                self.error = f"Falha na verificação de recursos: {error}"
                continue
            self.evaluate(values)
            if self._shutdown_started.is_set():
                break
