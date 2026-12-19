"""Proteção durante medições: interrompe se a máquina esquentar ou ficar sem memória.

Nunca altera nada no sistema; apenas lê sensores e decide parar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import sampler

MAX_TEMP_C = 80.0
MAX_TEMP_RISE_C = 15.0
RISE_CONFIRMATIONS = 2  # picos isolados do sensor (comuns no Tctl do Ryzen) não contam
MIN_AVAILABLE_FRACTION = 0.12
MIN_AVAILABLE_BYTES = 800 * 1024 * 1024
MAX_SWAP_GROWTH_BYTES = 256 * 1024 * 1024


@dataclass
class SafetyGuard:
    max_temp_c: float = MAX_TEMP_C
    baseline_temps: dict[str, float] = field(default_factory=dict)
    baseline_throttle: dict[str, int] = field(default_factory=dict)
    baseline_swap: int = 0
    rise_strikes: int = 0

    @classmethod
    def start(cls) -> "SafetyGuard":
        mem = sampler.meminfo()
        return cls(
            baseline_temps=sampler.temperatures(),
            baseline_throttle=sampler.throttle_counts(),
            baseline_swap=mem.get("SwapTotal", 0) - mem.get("SwapFree", 0),
        )

    def check(self) -> str | None:
        """Motivo para interromper, ou None."""
        temps = sampler.temperatures()
        rising = None
        for name, value in temps.items():
            if value >= self.max_temp_c:
                return f"temperatura {name} em {value:.0f}°C (limite {self.max_temp_c:.0f}°C)"
            base = self.baseline_temps.get(name)
            if base is not None and value - base >= MAX_TEMP_RISE_C:
                rising = f"temperatura {name} subiu {value - base:.0f}°C durante o teste"
        if rising:
            self.rise_strikes += 1
            if self.rise_strikes >= RISE_CONFIRMATIONS:
                return rising
        else:
            self.rise_strikes = 0
        for name, count in sampler.throttle_counts().items():
            if count > self.baseline_throttle.get(name, count):
                return f"throttling térmico detectado ({name})"
        mem = sampler.meminfo()
        total = mem.get("MemTotal", 0)
        available = mem.get("MemAvailable", total)
        if total and (available < total * MIN_AVAILABLE_FRACTION or available < MIN_AVAILABLE_BYTES):
            return f"memória disponível baixa ({available / 2**20:.0f} MiB)"
        swap = mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)
        if swap - self.baseline_swap > MAX_SWAP_GROWTH_BYTES:
            return f"uso de swap cresceu {(swap - self.baseline_swap) / 2**20:.0f} MiB"
        return None
