"""Gerenciador de funcionalidades: perfis, ativação, intervalos, pausas e consumo.

Ideia central: uma funcionalidade *implementada* não precisa estar *rodando*
o tempo todo. Cada funcionalidade tem um estado efetivo calculado a partir de:

1. o perfil ativo (``padrao``, ``economica``, ``equilibrada``, ``completa``
   ou ``auto``);
2. exceções do usuário para aquele perfil (ativar/desativar, intervalo, auto);
3. pausas temporárias (manuais ou automáticas), sempre com motivo.

O perfil padrão é ``padrao``, que mantém exatamente o comportamento anterior.
Nenhum perfil apaga código ou desativa algo de forma permanente: trocar de
perfil ou retomar uma pausa volta tudo ao normal.

O estado fica em ``<dados>/features.json`` e é relido quando o arquivo muda,
então ``betty skills ...`` em outro terminal afeta a Betty em execução.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ESSENCIAL = "essencial"
LEVE = "leve"
MODERADA = "moderada"
PESADA = "pesada"
SOB_DEMANDA = "desnecessária em segundo plano"
OPCIONAL = "opcional"

PROFILES = ("padrao", "economica", "equilibrada", "completa", "auto")


@dataclass(frozen=True)
class Feature:
    name: str
    label: str
    classification: str
    continuous: bool                  # precisa rodar em segundo plano para funcionar?
    default_interval: float | None    # segundos entre execuções (None = não periódico)
    threads: tuple[str, ...] = ()     # nomes de thread usados para medir consumo
    aliases: tuple[str, ...] = ()
    heavy: bool = False               # usa modelo grande/câmera/navegador
    lower_cost: str = ""
    # perfil -> (ativa?, intervalo); ausência = padrão da funcionalidade
    profiles: dict[str, tuple[bool, float | None]] = field(default_factory=dict)


def _p(enabled: bool, interval: float | None = None) -> tuple[bool, float | None]:
    return enabled, interval


FEATURES: dict[str, Feature] = {
    f.name: f
    for f in (
        Feature(
            "facial_check", "detecção facial", PESADA, True, 0.2,
            threads=("betty-facial-check",), aliases=("face check", "deteccao facial", "facial", "camera"),
            heavy=True,
            lower_cost="menos detecções por segundo; pular detecção enquanto há teclado/mouse ativo",
            profiles={"economica": _p(False), "equilibrada": _p(True, 0.5), "completa": _p(True, 0.2)},
        ),
        Feature(
            "screen_monitor", "comentários periódicos da tela", PESADA, False, 20 * 60,
            threads=("betty-screen-monitor",), aliases=("comentarios da tela", "monitor de tela", "tela"),
            heavy=True,
            lower_cost="sob demanda (\"Betty, leia a tela\"); só com usuário presente e sem outra tarefa pesada",
            profiles={"economica": _p(False), "equilibrada": _p(True, 45 * 60), "completa": _p(True, 20 * 60)},
        ),
        Feature(
            "voice", "comando de voz (palavra de ativação)", MODERADA, True, None,
            threads=("betty-voice",), aliases=("voz", "microfone", "escuta"),
            lower_cost="Vosk é leve; o Parakeet (transcrição) é pesado em RAM e carrega no 1º comando",
            profiles={"economica": _p(False)},
        ),
        Feature(
            "attention", "reclamações por ociosidade", LEVE, True, 10,
            threads=("betty-attention",), aliases=("atencao", "reclamacoes"),
            profiles={"economica": _p(True, 30), "equilibrada": _p(True, 15)},
        ),
        Feature(
            "reminders", "lembretes da agenda", ESSENCIAL, True, 15,
            threads=("betty-reminders",), aliases=("lembretes", "agenda"),
            profiles={"economica": _p(True, 30)},
        ),
        Feature(
            "input_activity", "atividade de teclado/mouse", LEVE, True, 2,
            threads=("betty-input-activity", "betty-input"), aliases=("mouse", "atividade"),
            profiles={"economica": _p(True, 5)},
        ),
        Feature(
            "typing_monitor", "corretor de digitação", OPCIONAL, True, None,
            threads=("betty-typing",), aliases=("digitacao", "corretor", "olhar"),
            lower_cost="análise só após pausa na digitação; nunca tecla a tecla",
            profiles={"economica": _p(False), "completa": _p(True)},
        ),
        Feature(
            "typing_suggestions", "sugestões ao digitar (Qwen)", OPCIONAL, False, 15 * 60,
            aliases=("sugestoes",), heavy=True,
            lower_cost="no máximo uma a cada 15 min, só com texto longo e Ollama livre",
            profiles={"economica": _p(False), "equilibrada": _p(False), "completa": _p(True, 15 * 60)},
        ),
        Feature(
            "autonomy", "pesquisas autônomas", PESADA, False, 6 * 3600,
            threads=("betty-autonomy-scheduler",), aliases=("autonomia", "pesquisas"),
            heavy=True,
            lower_cost="só com PC ocioso e recursos livres (já é assim); menos atividades por dia",
            profiles={"economica": _p(False), "equilibrada": _p(True, 12 * 3600)},
        ),
        Feature(
            "app_index", "índice de aplicativos", LEVE, True, 24 * 3600,
            threads=("betty-application-index",), aliases=("indice", "aplicativos"),
        ),
        Feature(
            "sync", "sincronização Supabase", LEVE, True, 60,
            threads=("betty-supabase-sync",), aliases=("sincronizacao", "supabase"),
            profiles={"economica": _p(True, 300), "equilibrada": _p(True, 120)},
        ),
        Feature(
            "discord", "Discord", LEVE, True, None,
            threads=("betty-discord",), aliases=("discord",),
        ),
        Feature(
            "resource_monitor", "proteção de recursos", ESSENCIAL, True, 5,
            threads=("betty-resource-monitor",), aliases=("recursos",),
            profiles={"economica": _p(True, 10)},
        ),
        Feature(
            "battery_monitor", "bateria", LEVE, True, 40,
            threads=("betty-monitor",), aliases=("bateria",),
            profiles={"economica": _p(True, 120)},
        ),
        Feature(
            "ollama_health", "aviso de Ollama fora do ar", LEVE, True, 60,
            threads=("betty-ollama-health",), aliases=("ollama",),
            profiles={"economica": _p(True, 300), "equilibrada": _p(True, 120)},
        ),
        Feature(
            "tts", "fala (Kokoro/Piper)", MODERADA, False, None,
            threads=("betty-tts-generator",), aliases=("fala",),
            lower_cost="já é sob demanda; o modelo fica em RAM depois da 1ª fala",
        ),
        Feature(
            "browser", "navegador da Betty", SOB_DEMANDA, False, None,
            aliases=("navegador", "firefox"), heavy=True,
            lower_cost="já é sob demanda; fechar quando a tarefa termina",
        ),
        Feature(
            "tasks", "motor de tarefas", LEVE, True, 5,
            threads=("betty-tasks",), aliases=("tarefas", "tarefa", "planejador"),
            lower_cost="ocioso só consulta o SQLite a cada 5 s; etapas pesadas usam o modelo",
        ),
        Feature(
            "health_history", "histórico de saúde do PC", LEVE, True, 60,
            threads=("betty-health-history",), aliases=("historico de saude", "saude"),
            profiles={"economica": _p(True, 300)},
        ),
        Feature(
            "learning", "aprendizado de uso", LEVE, False, None,
            aliases=("aprendizado", "aprender"),
            lower_cost="só grava contadores quando um comando termina",
        ),
        Feature(
            "avatar", "avatar visual (PNGTuber)", OPCIONAL, True, None,
            threads=("betty-avatar",), aliases=("avatar", "pngtuber", "personagem"),
            lower_cost="processo próprio; oculto não anima; desativado não carrega a interface",
            profiles={"economica": _p(True, 0.25)},  # no econômico, no máximo 4 quadros/s
        ),
        Feature(
            "control_center", "painel de controle", SOB_DEMANDA, False, None,
            aliases=("painel", "control center"),
            lower_cost="só roda quando aberto (servidor local, 1 thread)",
        ),
    )
}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def resolve(name: str) -> Feature | None:
    """Encontra uma funcionalidade pelo nome, rótulo ou apelido."""
    wanted = _normalize(name).replace("-", "_").replace(" ", "_")
    if wanted in FEATURES:
        return FEATURES[wanted]
    text = _normalize(name)
    for feature in FEATURES.values():
        candidates = (_normalize(feature.label), *(_normalize(a) for a in feature.aliases))
        if any(c and (c == text or re.search(rf"\b{re.escape(c)}\b", text)) for c in candidates):
            return feature
    return None


_PADRAO_ENV = {
    # No perfil padrão estas continuam dependendo das variáveis de antes.
    "typing_monitor": "BETTY_TYPING_MONITOR",
    "typing_suggestions": "BETTY_TYPING_SUGGESTIONS",
}


def _padrao_enabled(name: str) -> bool:
    env = _PADRAO_ENV.get(name)
    if env is None:
        return True
    return os.environ.get(env, "").strip().lower() in {"1", "true", "sim", "yes"}


def machine_profile() -> str:
    """Perfil recomendado para o hardware (usado pelo perfil ``auto``)."""
    from .diagnostics.sampler import meminfo

    total_gib = meminfo().get("MemTotal", 16 * 2**30) / 2**30
    cpus = os.cpu_count() or 4
    if total_gib < 7.5 or cpus <= 4:
        return "economica"
    if total_gib < 14 or cpus <= 8:
        return "equilibrada"
    return "completa"


class FeatureManager:
    def __init__(self, path: Path | None = None, *, clock=time.time) -> None:
        if path is None:
            from .platform import betty_data_dir

            path = betty_data_dir() / "features.json"
        self.path = Path(path)
        self.clock = clock
        self._lock = threading.RLock()
        self._mtime = None
        self._last_stat = 0.0
        self._state: dict = {"profile": None, "overrides": {}, "paused": {}}
        self._auto_paused: dict[str, str] = {}
        self._cpu_marks: tuple[float, dict[str, int]] | None = None
        self._load()

    # -- persistência -----------------------------------------------------
    def _load(self) -> None:
        try:
            stat = self.path.stat()
        except OSError:
            return
        if stat.st_mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._state = {
                "profile": data.get("profile"),
                "overrides": data.get("overrides") or {},
                "paused": data.get("paused") or {},
            }
            self._mtime = stat.st_mtime

    def _refresh(self) -> None:
        now = time.monotonic()
        if now - self._last_stat >= 2.0:
            self._last_stat = now
            self._load()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.path)
        try:
            self._mtime = self.path.stat().st_mtime
        except OSError:
            pass

    # -- perfil -----------------------------------------------------------
    def profile(self) -> str:
        with self._lock:
            self._refresh()
            configured = self._state.get("profile") or os.environ.get("BETTY_PROFILE", "padrao")
            configured = configured.strip().lower()
            return configured if configured in PROFILES else "padrao"

    def effective_profile(self) -> str:
        profile = self.profile()
        return machine_profile() if profile == "auto" else profile

    def set_profile(self, profile: str) -> None:
        profile = profile.strip().lower()
        if profile not in PROFILES:
            raise ValueError(f"perfil desconhecido: {profile} (use {', '.join(PROFILES)})")
        with self._lock:
            self._state["profile"] = profile
            self._save()

    # -- configuração efetiva ---------------------------------------------
    def _override(self, name: str, profile: str) -> dict:
        return self._state.get("overrides", {}).get(profile, {}).get(name, {})

    def configured_enabled(self, name: str) -> bool:
        feature = FEATURES[name]
        with self._lock:
            self._refresh()
            profile = self.effective_profile()
            override = self._override(name, self.profile()) or self._override(name, profile)
            if "enabled" in override:
                return bool(override["enabled"])
            if profile == "padrao":
                return _padrao_enabled(name)
            if name in _PADRAO_ENV and profile not in feature.profiles:
                return _padrao_enabled(name)  # recursos de privacidade: continuam opt-in
            return feature.profiles.get(profile, (True, None))[0]

    def interval(self, name: str, default: float | None = None) -> float | None:
        feature = FEATURES[name]
        with self._lock:
            self._refresh()
            profile = self.effective_profile()
            override = self._override(name, self.profile()) or self._override(name, profile)
            if override.get("interval"):
                return float(override["interval"])
            if profile != "padrao":
                value = feature.profiles.get(profile, (True, None))[1]
                if value:
                    return float(value)
            return default if default is not None else feature.default_interval

    def automatic(self, name: str) -> bool:
        """Execução automática (False = só quando o usuário pedir)."""
        with self._lock:
            self._refresh()
            override = self._override(name, self.profile())
            return bool(override.get("auto", True))

    def pause_reason(self, name: str) -> str | None:
        with self._lock:
            self._refresh()
            paused = self._state.get("paused", {}).get(name)
            if paused:
                until = paused.get("until")
                if until is None or until > self.clock():
                    return paused.get("reason") or "pausada pelo usuário"
            return self._auto_paused.get(name)

    def should_run(self, name: str) -> bool:
        """Ativa, automática e sem pausa."""
        return self.configured_enabled(name) and self.automatic(name) and self.pause_reason(name) is None

    def status(self, name: str) -> dict:
        feature = FEATURES[name]
        enabled = self.configured_enabled(name)
        reason = self.pause_reason(name)
        if not enabled:
            state, why = "desativada", f"desativada no perfil {self.effective_profile()}"
        elif not self.automatic(name):
            state, why = "sob demanda", "execução automática desligada"
        elif reason:
            state, why = "pausada", reason
        else:
            state, why = "ativa", ""
        paused = self._state.get("paused", {}).get(name) or {}
        return {
            "name": name,
            "label": feature.label,
            "classification": feature.classification,
            "state": state,
            "reason": why,
            "interval": self.interval(name),
            "paused_until": paused.get("until"),
            "continuous": feature.continuous,
        }

    # -- alterações (persistidas) -----------------------------------------
    def _set_override(self, name: str, key: str, value, profile: str | None) -> None:
        if name not in FEATURES:
            raise KeyError(name)
        profile = profile or self.profile()
        with self._lock:
            overrides = self._state.setdefault("overrides", {}).setdefault(profile, {})
            entry = overrides.setdefault(name, {})
            if value is None:
                entry.pop(key, None)
                if not entry:
                    overrides.pop(name, None)
            else:
                entry[key] = value
            self._save()

    def set_enabled(self, name: str, enabled: bool | None, *, profile: str | None = None) -> None:
        """Exceção por perfil. ``None`` remove a exceção (volta ao padrão do perfil)."""
        self._set_override(name, "enabled", enabled, profile)

    def set_interval(self, name: str, seconds: float | None, *, profile: str | None = None) -> None:
        if seconds is not None and seconds <= 0:
            raise ValueError("o intervalo precisa ser positivo")
        self._set_override(name, "interval", seconds, profile)

    def set_auto(self, name: str, automatic: bool | None, *, profile: str | None = None) -> None:
        self._set_override(name, "auto", automatic, profile)

    def pause(self, name: str, *, minutes: float | None = None, reason: str = "") -> None:
        if name not in FEATURES:
            raise KeyError(name)
        with self._lock:
            self._state.setdefault("paused", {})[name] = {
                "until": self.clock() + minutes * 60 if minutes else None,
                "reason": reason or "pausada pelo usuário",
            }
            self._save()

    def resume(self, name: str) -> None:
        with self._lock:
            self._state.setdefault("paused", {}).pop(name, None)
            self._auto_paused.pop(name, None)
            self._save()

    # -- pausas automáticas (não persistidas) ------------------------------
    def auto_pause(self, name: str, reason: str) -> None:
        with self._lock:
            self._auto_paused[name] = reason

    def auto_resume(self, name: str) -> None:
        with self._lock:
            self._auto_paused.pop(name, None)

    # -- consumo ----------------------------------------------------------
    def consumption(self, pid: int | None = None) -> dict[str, float]:
        """CPU (% de um núcleo) por funcionalidade desde a última chamada.

        Usa os nomes das threads. Funcionalidades que rodam em threads
        compartilhadas ou em outros processos (Ollama) não aparecem aqui.
        """
        from .diagnostics.sampler import CLK_TCK, thread_ticks

        pid = pid or os.getpid()
        now = time.monotonic()
        ticks = thread_ticks(pid)
        with self._lock:
            previous = self._cpu_marks
            self._cpu_marks = (now, ticks)
        if previous is None:
            return {}
        elapsed = max(1e-6, now - previous[0])
        result: dict[str, float] = {}
        for name, feature in FEATURES.items():
            total = 0
            for thread in feature.threads:
                key = thread[:15]
                total += ticks.get(key, 0) - previous[1].get(key, 0)
            if feature.threads:
                result[name] = round(100.0 * max(0, total) / CLK_TCK / elapsed, 2)
        return result


_manager: FeatureManager | None = None
_manager_lock = threading.Lock()


def get_manager() -> FeatureManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = FeatureManager()
        return _manager


def should_run(name: str) -> bool:
    try:
        return get_manager().should_run(name)
    except Exception:
        return True  # falha no gerenciador nunca desliga funcionalidades


def interval(name: str, default: float | None = None) -> float | None:
    try:
        return get_manager().interval(name, default)
    except Exception:
        return default


# -- coordenação de tarefas pesadas ---------------------------------------------

_heavy_lock = threading.Lock()
_heavy_owner: str | None = None


class heavy_task:
    """Evita duas tarefas pesadas ao mesmo tempo (ex.: moondream + Qwen + navegador).

    Uso não bloqueante: ``with heavy_task("screen") as ok: if ok: ...``
    """

    def __init__(self, owner: str, *, wait: float = 0.0) -> None:
        self.owner = owner
        self.wait = wait
        self.acquired = False

    def __enter__(self) -> bool:
        global _heavy_owner
        self.acquired = _heavy_lock.acquire(timeout=self.wait) if self.wait else _heavy_lock.acquire(blocking=False)
        if self.acquired:
            _heavy_owner = self.owner
        return self.acquired

    def __exit__(self, *exc) -> None:
        global _heavy_owner
        if self.acquired:
            _heavy_owner = None
            _heavy_lock.release()


def heavy_task_owner() -> str | None:
    return _heavy_owner


def memory_pressure(min_fraction: float = 0.15) -> str | None:
    """Motivo para adiar tarefas pesadas por falta de RAM, ou None."""
    from .diagnostics.sampler import meminfo

    mem = meminfo()
    total = mem.get("MemTotal")
    available = mem.get("MemAvailable")
    if total and available is not None and available < total * min_fraction:
        return f"memória disponível baixa ({available / 2**20:.0f} MiB)"
    return None
