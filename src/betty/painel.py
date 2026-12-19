"""Control Center: painel web local da Betty.

- Servidor ``http.server`` da biblioteca padrão, só em ``127.0.0.1``.
- Token aleatório por execução: obrigatório em todas as chamadas da API
  (cabeçalho ``X-Betty-Token``) e na URL da página. Sem o token: 403.
- Recusa ``Host`` diferente de localhost/127.0.0.1 (proteção contra DNS rebinding).
- Ações (POST) são uma lista fechada: pausar/retomar autonomia, funcionalidades
  e tarefas, trocar perfil, pausar o monitor de digitação. Nada executa comandos
  arbitrários.

Abra com "Betty, abre o painel" ou ``betty painel``.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
_STARTED = time.time()


# --- coleta de estado --------------------------------------------------------

def _main_module():
    return sys.modules.get("betty.main")


def _thread_cpu() -> list[dict]:
    """CPU acumulada por thread da Betty (nomes "betty-*"), de /proc/self/task."""
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    rows = []
    for task in Path("/proc/self/task").glob("*"):
        try:
            name = (task / "comm").read_text().strip()
            stat = (task / "stat").read_text()
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 2:].split()
        seconds = (int(fields[11]) + int(fields[12])) / hz
        rows.append({"thread": name, "cpu_s": round(seconds, 1)})
    merged: dict[str, float] = {}
    for row in rows:
        merged[row["thread"]] = merged.get(row["thread"], 0) + row["cpu_s"]
    return sorted(({"thread": k, "cpu_s": round(v, 1)} for k, v in merged.items()),
                  key=lambda row: -row["cpu_s"])[:15]


def _self_memory_mb() -> float | None:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


def _loaded_models() -> list[dict] | None:
    try:
        from .health import _get_json, ollama_host

        data = _get_json(f"{ollama_host()}/api/ps", 2)
    except Exception:
        return None
    return [{"nome": m.get("name"), "ram_mb": round((m.get("size") or 0) / 2**20)}
            for m in data.get("models", []) if isinstance(m, dict)]


def recent_errors(limit: int = 15) -> list[dict]:
    from .platform import betty_data_dir

    path = betty_data_dir() / "betty.log"
    try:
        with path.open("rb") as handle:
            handle.seek(max(0, path.stat().st_size - 256 * 1024))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    errors = []
    for line in reversed(lines):
        parts = line.split(" ", 3)
        if len(parts) == 4 and parts[1] in ("ERROR", "WARNING", "CRITICAL"):
            event, _, details = parts[3].partition(" ")
            errors.append({"quando": parts[0], "nivel": parts[1], "evento": event,
                           "detalhes": details[:300]})
            if len(errors) >= limit:
                break
    return errors


def _safe(callable_, default=None):
    try:
        return callable_()
    except Exception as error:
        return default if default is not None else {"erro": f"{type(error).__name__}: {error}"}


def collect_state() -> dict:
    from . import features
    from .monitoramento import max_temperature, ram_percent

    b = _main_module()
    manager = features.get_manager()
    state = {
        "betty": {
            "rodando_desde": time.strftime("%d/%m %H:%M", time.localtime(_STARTED)),
            "perfil": manager.effective_profile(),
            "ocupada": bool(b and b.task_in_progress.is_set()),
            "assistente_ativa": b is not None,
        },
        "recursos": {
            "ram_sistema": ram_percent(),
            "temperatura": max_temperature(),
            "ram_betty_mb": _self_memory_mb(),
            "cpu_por_thread": _thread_cpu(),
        },
        "modelos": _safe(_loaded_models, []),
        "skills": [dict(manager.status(name), nome=name) for name in features.FEATURES],
        "tarefas": _safe(_tasks, []),
        "erros": _safe(recent_errors, []),
        "agenda": _safe(_agenda, []),
        "contexto": _safe(_context, "indisponível"),
        "plugins": _safe(_plugins, []),
        "privacidade": _privacy(manager),
    }
    if b is not None and b._autonomy_manager is not None:
        state["autonomia"] = _safe(b._autonomy_manager.status)
    return state


def _tasks() -> list[dict]:
    from .tarefas import get_engine

    return [{"id": t.id, "titulo": t.title, "estado": t.status, "progresso": t.progress(),
             "prioridade": t.priority, "erro": t.error}
            for t in get_engine().list(active_only=False, limit=15)]


def _agenda() -> list[dict]:
    from .skills.agenda import list_pending_reminders

    return [{"id": r["id"], "titulo": r["title"], "quando": r["due_at"]}
            for r in list_pending_reminders()[:10]]


def _context() -> str:
    from .contexto import current_context

    return current_context().describe()


def _plugins() -> list[str]:
    from .plugins import describe

    return describe()


def _privacy(manager) -> dict:
    monitor = None
    try:
        from .skills.typing.monitor import get_monitor

        monitor = get_monitor()
    except Exception:
        pass
    return {
        "monitor_digitacao": ("pausado" if monitor and getattr(monitor, "paused", False) else
                              "ligado" if monitor else "desligado"),
        "aprendizado": manager.status("learning")["state"],
        "deteccao_contexto": os.environ.get("BETTY_CONTEXT_DETECTION", "1") != "0",
    }


# --- ações -------------------------------------------------------------------

MAX_MESSAGE = 2000


def send_message(texto: str, *, falar: bool = False) -> list[str]:
    """Mensagem do dono pelo painel: mesmo caminho do terminal (e do Discord).

    O painel só aceita conexões do próprio PC com o token da sessão, então a
    mensagem vale como texto digitado no terminal. Confirmações (desligar,
    instalar pacotes...) continuam exigindo a frase de confirmação.
    As respostas voltam para o painel; com ``falar`` a Betty também fala.
    """
    texto = " ".join(str(texto or "").split())[:MAX_MESSAGE]
    if not texto:
        raise ValueError("mensagem vazia")
    b = _main_module()
    if b is None or not hasattr(b, "executar_comando_remoto"):
        raise ValueError("a Betty não está rodando (painel avulso); inicie com 'uv run betty'")
    respostas = b.executar_comando_remoto(texto)
    if falar and respostas:
        try:
            b.speak(" ".join(respostas))
        except Exception:
            pass
    return respostas or ["(sem resposta)"]


def perform(action: str, data: dict) -> str:
    from . import features

    manager = features.get_manager()
    b = _main_module()
    if action == "perfil":
        manager.set_profile(str(data["perfil"]))
        return f"perfil {data['perfil']}"
    if action in ("pausar_skill", "retomar_skill"):
        name = str(data["nome"])
        if name not in features.FEATURES:
            raise ValueError("funcionalidade desconhecida")
        if action == "pausar_skill":
            manager.pause(name, minutes=data.get("minutos"), reason="pausada pelo painel")
        else:
            manager.resume(name)
        return f"{name}: {action.split('_')[0]}"
    if action in ("pausar_autonomia", "retomar_autonomia"):
        if b is None or b._autonomy_manager is None:
            manager.pause("autonomy", reason="pausada pelo painel") if action.startswith("pausar") \
                else manager.resume("autonomy")
        elif action.startswith("pausar"):
            b._autonomy_manager.pause()
        else:
            b._autonomy_manager.resume()
        return action.replace("_", " ")
    if action in ("pausar_tarefa", "retomar_tarefa", "cancelar_tarefa"):
        from .tarefas import get_engine

        engine = get_engine()
        task_id = int(data["id"])
        ok = {"pausar_tarefa": engine.pause, "retomar_tarefa": engine.resume,
              "cancelar_tarefa": engine.cancel}[action](task_id)
        return f"tarefa {task_id}: {'ok' if ok else 'estado não permite'}"
    if action in ("pausar_digitacao", "retomar_digitacao"):
        from .skills.typing.monitor import get_monitor

        monitor = get_monitor()
        if monitor is None:
            raise ValueError("monitor de digitação desligado")
        monitor.pause() if action.startswith("pausar") else monitor.resume()
        return action.replace("_", " ")
    raise ValueError(f"ação desconhecida: {action}")


# --- HTTP --------------------------------------------------------------------

PAGE = Path(__file__).with_name("painel.html")


class _Handler(BaseHTTPRequestHandler):
    server_version = "BettyPainel/1"
    token = ""

    def log_message(self, *args):  # sem log de acesso no terminal
        pass

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ALLOWED_HOSTS

    def _token_ok(self, query) -> bool:
        given = self.headers.get("X-Betty-Token") or query.get("token", [""])[0]
        return bool(given) and secrets.compare_digest(given, self.token)

    def _send(self, status, body: bytes, content_type="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data, ensure_ascii=False, default=str).encode())

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if not self._host_ok() or not self._token_ok(query):
            return self._json(HTTPStatus.FORBIDDEN, {"erro": "proibido"})
        if url.path == "/":
            return self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
        if url.path == "/api/estado":
            return self._json(HTTPStatus.OK, collect_state())
        return self._json(HTTPStatus.NOT_FOUND, {"erro": "não encontrado"})

    def do_POST(self):
        url = urlparse(self.path)
        if not self._host_ok() or not self.headers.get("X-Betty-Token") or not self._token_ok({}):
            return self._json(HTTPStatus.FORBIDDEN, {"erro": "proibido"})
        if url.path not in ("/api/acao", "/api/mensagem"):
            return self._json(HTTPStatus.NOT_FOUND, {"erro": "não encontrado"})
        length = min(int(self.headers.get("Content-Length") or 0), 10_000)
        if url.path == "/api/mensagem":
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
                respostas = send_message(str(data.get("texto", "")), falar=bool(data.get("falar")))
            except (ValueError, TypeError) as error:
                return self._json(HTTPStatus.BAD_REQUEST, {"erro": str(error)})
            except Exception as error:  # um comando quebrado não derruba o painel
                return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"erro": type(error).__name__})
            return self._json(HTTPStatus.OK, {"ok": True, "respostas": respostas})
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            result = perform(str(data.get("acao", "")), data)
        except (ValueError, KeyError, TypeError) as error:
            return self._json(HTTPStatus.BAD_REQUEST, {"erro": str(error)})
        return self._json(HTTPStatus.OK, {"ok": True, "resultado": result})


class ControlCenter:
    def __init__(self, port: int | None = None):
        self.token = secrets.token_urlsafe(24)
        handler = type("Handler", (_Handler,), {"token": self.token})
        port = int(os.environ.get("BETTY_PANEL_PORT", "0")) if port is None else port
        self.server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/?token={self.token}"

    def start(self) -> str:
        self.thread = threading.Thread(target=self.server.serve_forever, name="betty-painel",
                                       daemon=True)
        self.thread.start()
        return self.url

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


_center: ControlCenter | None = None
_center_lock = threading.Lock()


def open_panel(*, browser: bool = True) -> str:
    global _center
    with _center_lock:
        if _center is None:
            _center = ControlCenter()
            _center.start()
        url = _center.url
    if browser:
        import webbrowser

        webbrowser.open(url)
    return url
