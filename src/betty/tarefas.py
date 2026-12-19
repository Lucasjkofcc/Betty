"""Motor de tarefas: planos em etapas, com dependências, prioridade e verificação.

- Uma tarefa tem etapas; cada etapa é de um *tipo* registrado em
  ``STEP_KINDS`` (abrir programa, criar lembrete, pesquisar...). Só tipos
  registrados podem ser executados: um plano gerado pelo modelo nunca vira
  código ou comando arbitrário.
- Uma etapa só começa quando as etapas de que depende terminaram.
- Uma etapa só conta como concluída se a verificação do tipo confirmar o
  resultado (o programa está aberto, o lembrete existe, a pasta foi criada).
- Tarefas urgentes (prioridade maior) passam na frente.
- O estado fica em SQLite: depois de reiniciar, tarefas interrompidas voltam
  para a fila.
- O executor só trabalha quando o computador está disponível (Betty livre e a
  funcionalidade ``tasks`` ativa no gerenciador).
- Ações que pedem confirmação (desligar, enviar mensagem, enviar formulário)
  nunca são confirmadas por uma tarefa: a etapa falha pedindo a confirmação
  do usuário.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .platform import betty_data_dir

MAX_STEPS = 12
MAX_ATTEMPTS = 2
IDLE_WAIT = 5.0

PENDING, RUNNING, PAUSED, DONE, FAILED, CANCELLED = (
    "pendente", "executando", "pausada", "concluída", "falhou", "cancelada",
)
ACTIVE_STATES = (PENDING, RUNNING, PAUSED)


class StepError(Exception):
    """Falha esperada de uma etapa (mensagem curta para o usuário)."""


@dataclass
class StepKind:
    name: str
    description: str
    run: Callable[[dict, list], object]
    verify: Callable[[dict, object], bool] = lambda params, result: True
    params: tuple[str, ...] = ()


STEP_KINDS: dict[str, StepKind] = {}


def register_step_kind(kind: StepKind) -> None:
    STEP_KINDS[kind.name] = kind


# --- Tipos de etapa padrão ---------------------------------------------------

def _app():
    from .commands import app

    return app()


def _run_wait(params, inputs=()):
    seconds = min(3600.0, max(0.0, float(params.get("segundos", 1))))
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(min(1.0, deadline - time.monotonic()))
    return seconds


def _run_reminder(params, inputs=()):
    lembrete = _app().create_reminder(
        params["quando"], params.get("recorrencia", "none"), params["titulo"]
    )
    return lembrete.get("id")


def _verify_reminder(params, result):
    try:
        return any(item.get("id") == result for item in _app().list_pending_reminders())
    except Exception:
        return False


def _run_open_program(params, inputs=()):
    return _app().open_program(params["nome"])


def _verify_open_program(params, result):
    from .sistema_operacional import wait_for_process

    return wait_for_process(params["nome"], timeout=8.0)


def _safe_user_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.home() / path
    path = path.resolve()
    home = Path.home().resolve()
    if path != home and home not in path.parents:
        raise StepError("só posso criar pastas dentro da sua pasta pessoal")
    return path


def _run_make_dir(params, inputs=()):
    path = _safe_user_path(params["caminho"])
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def _verify_make_dir(params, result):
    return Path(str(result)).is_dir()


def _run_search(params, inputs=()):
    b = _app()
    consulta = str(params["consulta"])
    resultados = b.search_web(consulta) or []
    if not resultados:
        raise StepError("a pesquisa não retornou resultados")
    fontes = [
        {"titulo": str(item.get("title", ""))[:200],
         "url": str(item.get("url") or item.get("href") or "")}
        for item in resultados if isinstance(item, dict)
    ]
    return {"consulta": consulta, "resumo": b.summarize_search(consulta, resultados),
            "fontes": [fonte for fonte in fontes if fonte["url"]]}


def _texts_and_sources(inputs):
    textos, fontes = [], []
    for item in inputs:
        if isinstance(item, dict):
            textos.extend(item.get("secoes", []))  # resumos que a comparação recebeu
            titulo = item.get("consulta") or item.get("titulo") or "resultado"
            corpo = item.get("comparacao") or item.get("resumo") or ""
            if corpo:
                textos.append(f"## {titulo}\n{corpo}")
            fontes.extend(item.get("fontes", []))
        elif item:
            textos.append(str(item))
    unicas, vistas = [], set()
    for fonte in fontes:
        if fonte.get("url") and fonte["url"] not in vistas:
            vistas.add(fonte["url"])
            unicas.append(fonte)
    return textos, unicas


COMPARE_PROMPT = """Compare as opções descritas nos resumos de pesquisa abaixo.
Use só as informações fornecidas; se faltar dado, diga que falta. Responda em português do
Brasil com: uma lista curta de prós e contras de cada opção e uma recomendação final
justificada. Não invente preços, números ou fontes."""


def _run_compare(params, inputs=()):
    textos, fontes = _texts_and_sources(inputs)
    if len(textos) < 1:
        raise StepError("não há resultados anteriores para comparar")
    from .qwen import _call_qwen

    criterios = str(params.get("criterios", "")).strip()
    pedido = (f"Critérios: {criterios}\n\n" if criterios else "") + "\n\n".join(textos)
    comparacao = _call_qwen(COMPARE_PROMPT, pedido[:6000], temperature=0.2, max_tokens=700).strip()
    if not comparacao:
        raise StepError("o modelo não devolveu a comparação")
    return {"titulo": "Comparação", "comparacao": comparacao, "fontes": fontes, "secoes": textos}


def reports_dir() -> Path:
    for name in ("Documentos", "Documents"):
        base = Path.home() / name
        if base.is_dir():
            return base / "Betty" / "Relatórios"
    return Path.home() / "Betty" / "Relatórios"


def _slug(texto: str) -> str:
    import re
    import unicodedata

    plain = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", plain).strip("-").lower()[:60] or "relatorio"


def _run_report(params, inputs=()):
    """Escreve um relatório Markdown com as seções anteriores e as referências."""
    textos, fontes = _texts_and_sources(inputs)
    if not textos:
        raise StepError("não há conteúdo das etapas anteriores para o relatório")
    titulo = str(params.get("titulo") or "Relatório da Betty")[:120]
    pasta = reports_dir()
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"{time.strftime('%Y-%m-%d-%H%M')}-{_slug(titulo)}.md"
    linhas = [f"# {titulo}", "", f"Gerado pela Betty em {time.strftime('%d/%m/%Y %H:%M')}.",
              "Conteúdo resumido por um modelo local a partir das fontes abaixo: confira "
              "as fontes antes de decidir.", ""]
    linhas += [texto + "\n" for texto in textos]
    if fontes:
        linhas += ["## Referências", ""]
        linhas += [f"{n}. [{f.get('titulo') or f['url']}]({f['url']})" for n, f in enumerate(fontes, 1)]
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return {"arquivo": str(caminho), "fontes": len(fontes)}


def _verify_report(params, result):
    try:
        path = Path(result["arquivo"])
        return path.is_file() and path.stat().st_size > 0
    except (KeyError, TypeError, OSError):
        return False


_FAILURE_MARKERS = ("não consegui", "nao consegui", "não encontrei", "falha", "indisponível")


def _run_command(params, inputs=()):
    """Roda um comando da Betty sem falar e sem permitir confirmações."""
    b = _app()

    def pendencias():
        return {name: getattr(b, name) for name in dir(b) if name.startswith("pending_")}

    before = pendencias()
    respostas = b.executar_comando_remoto(params["texto"])
    after = pendencias()
    if after != before:
        for name, value in before.items():  # nada fica esperando confirmação "por trás"
            setattr(b, name, value)
        for name in after.keys() - before.keys():
            setattr(b, name, None)
        raise StepError("essa etapa precisa da sua confirmação; faça-a diretamente")
    return respostas


def _verify_command(params, result):
    if not result:
        return False
    texto = " ".join(str(item) for item in result).casefold()
    return not any(marker in texto for marker in _FAILURE_MARKERS)


def _run_notify(params, inputs=()):
    _app().responder(str(params.get("mensagem", ""))[:500], personalizar=False)
    return True


for _kind in (
    StepKind("esperar", "espera alguns segundos", _run_wait, params=("segundos",)),
    StepKind("lembrete", "cria um lembrete", _run_reminder, _verify_reminder,
             params=("quando", "titulo")),
    StepKind("abrir_programa", "abre um programa e confere se abriu", _run_open_program,
             _verify_open_program, params=("nome",)),
    StepKind("criar_pasta", "cria uma pasta na sua pasta pessoal", _run_make_dir,
             _verify_make_dir, params=("caminho",)),
    StepKind("pesquisar", "pesquisa na web e resume com as fontes", _run_search,
             lambda params, result: bool(result and result.get("resumo")), params=("consulta",)),
    StepKind("comparar", "compara os resultados das etapas de que depende (critérios opcionais)",
             _run_compare, lambda params, result: bool(result and result.get("comparacao"))),
    StepKind("relatorio", "escreve um relatório Markdown com as etapas de que depende e as fontes",
             _run_report, _verify_report, params=("titulo",)),
    StepKind("comando", "executa um comando comum da Betty", _run_command, _verify_command,
             params=("texto",)),
    StepKind("avisar", "avisa você", _run_notify, params=("mensagem",)),
):
    register_step_kind(_kind)


# --- Armazenamento -----------------------------------------------------------

MAX_RESULT_CHARS = 20_000


def _encode(result) -> str:
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = json.dumps(str(result), ensure_ascii=False)
    return text[:MAX_RESULT_CHARS]


def _decode(text: str):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text

@dataclass
class Step:
    id: int
    index: int
    kind: str
    params: dict
    depends_on: list[int]
    status: str
    result: str = ""
    attempts: int = 0


@dataclass
class Task:
    id: int
    title: str
    priority: int
    status: str
    created_at: float
    run_after: float
    error: str = ""
    steps: list[Step] = field(default_factory=list)

    def progress(self) -> str:
        done = sum(1 for step in self.steps if step.status == DONE)
        return f"{done}/{len(self.steps)}"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 5,
    status TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'usuario',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    run_after REAL NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    kind TEXT NOT NULL,
    params TEXT NOT NULL,
    depends_on TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0
);
"""


class TaskEngine:
    def __init__(self, path: Path | str | None = None, *, is_available=None, notify=None,
                 clock=time.time):
        self.path = Path(path) if path else betty_data_dir() / "tarefas.sqlite3"
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self.is_available = is_available or (lambda: True)
        self.notify = notify or (lambda texto: None)
        self.clock = clock
        self.recover_interrupted()

    def close(self):
        with self._lock:
            self._db.close()

    # --- criação e consulta ---

    def create(self, title: str, steps: list[dict], *, priority: int = 5,
               origin: str = "usuario", run_after: float = 0.0) -> Task:
        if not steps:
            raise ValueError("a tarefa precisa de pelo menos uma etapa")
        if len(steps) > MAX_STEPS:
            raise ValueError(f"no máximo {MAX_STEPS} etapas")
        for number, step in enumerate(steps):
            kind = STEP_KINDS.get(step.get("tipo"))
            if kind is None:
                raise ValueError(f"tipo de etapa desconhecido: {step.get('tipo')!r}")
            missing = [name for name in kind.params if name not in step.get("parametros", {})]
            if missing:
                raise ValueError(f"etapa {number + 1} ({kind.name}) sem: {', '.join(missing)}")
            for dep in step.get("depende_de", []):
                if not isinstance(dep, int) or not 0 <= dep < number:
                    raise ValueError(f"etapa {number + 1}: dependência inválida {dep!r}")
        now = self.clock()
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO tasks (title, priority, status, origin, created_at, updated_at, run_after)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (title[:200], int(max(0, min(10, priority))), PENDING, origin, now, now, run_after),
            )
            task_id = cursor.lastrowid
            for number, step in enumerate(steps):
                self._db.execute(
                    "INSERT INTO steps (task_id, idx, kind, params, depends_on, status)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (task_id, number, step["tipo"], json.dumps(step.get("parametros", {})),
                     json.dumps(step.get("depende_de", [])), PENDING),
                )
        self._wake.set()
        return self.get(task_id)

    def get(self, task_id: int) -> Task | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                return None
            steps = [
                Step(s["id"], s["idx"], s["kind"], json.loads(s["params"]),
                     json.loads(s["depends_on"]), s["status"], s["result"], s["attempts"])
                for s in self._db.execute(
                    "SELECT * FROM steps WHERE task_id = ? ORDER BY idx", (task_id,)
                )
            ]
        return Task(row["id"], row["title"], row["priority"], row["status"],
                    row["created_at"], row["run_after"], row["error"], steps)

    def list(self, *, active_only: bool = True, limit: int = 20) -> list[Task]:
        query = "SELECT id FROM tasks"
        args: tuple = ()
        if active_only:
            query += f" WHERE status IN ({','.join('?' * len(ACTIVE_STATES))})"
            args = ACTIVE_STATES
        query += " ORDER BY priority DESC, created_at LIMIT ?"
        with self._lock:
            ids = [row[0] for row in self._db.execute(query, (*args, limit))]
        return [self.get(task_id) for task_id in ids]

    # --- controle ---

    def _set_status(self, task_id, status, error=""):
        with self._lock, self._db:
            changed = self._db.execute(
                "UPDATE tasks SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                (status, error, self.clock(), task_id),
            ).rowcount
        self._wake.set()
        return bool(changed)

    def pause(self, task_id: int) -> bool:
        task = self.get(task_id)
        return bool(task and task.status in (PENDING, RUNNING) and self._set_status(task_id, PAUSED))

    def resume(self, task_id: int) -> bool:
        task = self.get(task_id)
        return bool(task and task.status == PAUSED and self._set_status(task_id, PENDING))

    def cancel(self, task_id: int) -> bool:
        task = self.get(task_id)
        return bool(task and task.status in ACTIVE_STATES and self._set_status(task_id, CANCELLED))

    def recover_interrupted(self) -> int:
        """Tarefas/etapas que estavam executando quando a Betty parou voltam à fila."""
        with self._lock, self._db:
            self._db.execute("UPDATE steps SET status = ? WHERE status = ?", (PENDING, RUNNING))
            return self._db.execute(
                "UPDATE tasks SET status = ? WHERE status = ?", (PENDING, RUNNING)
            ).rowcount

    def suspend_running(self, reason: str = "") -> int:
        """No encerramento: devolve à fila o que estava em execução."""
        return self.recover_interrupted()

    def orphaned(self) -> list[int]:
        """Etapas marcadas como executando sem executor ativo (para o doctor)."""
        with self._lock:
            return [row[0] for row in self._db.execute(
                "SELECT DISTINCT task_id FROM steps WHERE status = ?", (RUNNING,)
            )]

    # --- execução ---

    def next_runnable(self) -> tuple[Task, Step] | None:
        now = self.clock()
        for task in self.list(active_only=True, limit=50):
            if task.status not in (PENDING, RUNNING) or task.run_after > now:
                continue
            done = {step.index for step in task.steps if step.status == DONE}
            for step in task.steps:
                if step.status == PENDING and all(dep in done for dep in step.depends_on):
                    return task, step
        return None

    def run_step(self, task: Task, step: Step) -> bool:
        kind = STEP_KINDS.get(step.kind)
        with self._lock, self._db:
            self._db.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                             (RUNNING, self.clock(), task.id))
            self._db.execute("UPDATE steps SET status = ?, attempts = attempts + 1 WHERE id = ?",
                             (RUNNING, step.id))
        error = ""
        ok = False
        result = None
        by_index = {s.index: s for s in task.steps}
        inputs = [_decode(by_index[d].result) for d in step.depends_on if d in by_index]
        try:
            if kind is None:
                raise StepError(f"tipo {step.kind} não está mais disponível")
            result = kind.run(step.params, inputs)
            ok = bool(kind.verify(step.params, result))
            if not ok:
                error = "o resultado não foi confirmado"
        except StepError as exc:
            error = str(exc)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]

        attempts = step.attempts + 1
        retry = not ok and attempts < MAX_ATTEMPTS and not error.startswith("essa etapa precisa")
        status = DONE if ok else (PENDING if retry else FAILED)
        with self._lock, self._db:
            self._db.execute("UPDATE steps SET status = ?, result = ? WHERE id = ?",
                             (status, _encode(result) if ok else error[:1000], step.id))
        self._finish_if_complete(task.id, failed_step=None if ok or retry else (step, error))
        return ok

    def _finish_if_complete(self, task_id, failed_step=None):
        task = self.get(task_id)
        if task is None or task.status in (PAUSED, CANCELLED):
            return
        if failed_step is not None:
            step, error = failed_step
            self._set_status(task_id, FAILED, f"etapa {step.index + 1} ({step.kind}): {error}")
            done = [s for s in task.steps if s.status == DONE]
            self.notify(
                f"A tarefa '{task.title}' falhou na etapa {step.index + 1} ({step.kind}): {error}. "
                f"Concluí {len(done)} de {len(task.steps)} etapas."
            )
        elif all(s.status == DONE for s in task.steps):
            self._set_status(task_id, DONE)
            final = _decode(task.steps[-1].result)
            extra = f" Resultado em {final['arquivo']}." if isinstance(final, dict) and final.get("arquivo") else ""
            self.notify(
                f"Tarefa '{task.title}' concluída e verificada ({len(task.steps)} etapas).{extra}"
            )
        else:
            self._set_status(task_id, PENDING)

    def run_once(self) -> bool:
        if not self.is_available():
            return False
        item = self.next_runnable()
        if item is None:
            return False
        self.run_step(*item)
        return True

    def run_forever(self, stop_event: threading.Event):
        while not stop_event.is_set():
            worked = False
            try:
                worked = self.run_once()
            except Exception as error:
                print(f"[Betty Tarefas] Erro no executor: {error}")
            if not worked and self._wake.wait(IDLE_WAIT):
                self._wake.clear()

    def describe(self, task: Task) -> str:
        partes = []
        for step in task.steps:
            deps = f" (depois de {', '.join(str(d + 1) for d in step.depends_on)})" if step.depends_on else ""
            partes.append(f"{step.index + 1}. {step.kind} {json.dumps(step.params, ensure_ascii=False)[:120]}"
                          f"{deps}: {step.status}")
        return f"Tarefa {task.id} — {task.title} [{task.status}, {task.progress()}]: " + "; ".join(partes)


# --- Planejamento ------------------------------------------------------------

PLAN_PROMPT = """Você divide um pedido em etapas para a assistente Betty executar.
Responda SOMENTE com JSON no formato:
{"titulo": "...", "etapas": [{"tipo": "...", "parametros": {...}, "depende_de": [índices anteriores]}]}
Tipos permitidos (use apenas estes):
%s
Regras: no máximo %d etapas; índices começam em 0; não invente tipos; se o pedido não
puder ser feito com esses tipos, responda {"titulo": "", "etapas": []}.
Datas de lembrete no formato AAAA-MM-DDTHH:MM.
Exemplo para "pesquisa notebooks A e B, compara e faz um relatório":
{"titulo": "Comparar A e B", "etapas": [
 {"tipo": "pesquisar", "parametros": {"consulta": "notebook A"}, "depende_de": []},
 {"tipo": "pesquisar", "parametros": {"consulta": "notebook B"}, "depende_de": []},
 {"tipo": "comparar", "parametros": {}, "depende_de": [0, 1]},
 {"tipo": "relatorio", "parametros": {"titulo": "A vs B"}, "depende_de": [2]}]}
"""


def plan_prompt() -> str:
    linhas = [
        f"- {kind.name}: {kind.description}; parâmetros: {', '.join(kind.params) or 'nenhum'}"
        for kind in STEP_KINDS.values()
    ]
    return PLAN_PROMPT % ("\n".join(linhas), MAX_STEPS)


def parse_plan(text: str) -> tuple[str, list[dict]]:
    """Extrai e valida o JSON do plano; erros viram ValueError."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("o modelo não devolveu um plano")
    data = json.loads(text[start:end + 1])
    title = str(data.get("titulo", "")).strip()
    steps = data.get("etapas") or []
    if not isinstance(steps, list) or not steps:
        raise ValueError("não consegui dividir esse pedido em etapas que eu sei executar")
    clean = []
    for step in steps[:MAX_STEPS]:
        if not isinstance(step, dict) or step.get("tipo") not in STEP_KINDS:
            raise ValueError(f"etapa com tipo não permitido: {step!r}"[:200])
        params = step.get("parametros") or {}
        deps = step.get("depende_de") or []
        clean.append({
            "tipo": step["tipo"],
            "parametros": {str(k): v for k, v in params.items()} if isinstance(params, dict) else {},
            "depende_de": [int(d) for d in deps if isinstance(d, (int, float))],
        })
    return title or "tarefa", clean


_RESEARCH = re.compile(r"\b(?:pesquis\w*|procur\w*|busc\w*)\s+(?:sobre\s+)?(.+)", re.I)
_TAIL = re.compile(
    r"[,;]?\s*(?:e\s+)?(?:depois\s+)?(?:compar\w*|prepar\w*|fa[zç]\w*|gera\w*|escrev\w*|cri\w*)\b.*$",
    re.I,
)


def heuristic_plan(pedido: str) -> tuple[str, list[dict]] | None:
    """Plano local para "pesquisa A e B, compara e prepara um relatório".

    Não depende do modelo; devolve None se o pedido não tiver essa forma.
    """
    texto = pedido.strip().rstrip(".!?")
    match = _RESEARCH.search(texto)
    if not match:
        return None
    lower = texto.casefold()
    wants_compare = "compar" in lower or " vs " in lower or " versus " in lower
    wants_report = "relat" in lower
    if not (wants_compare or wants_report):
        return None
    alvo = _TAIL.sub("", match.group(1)).strip(" ,;")
    alvo = re.sub(r"^(?:isso|isto|as opções|as opcoes)\s*", "", alvo, flags=re.I)
    opcoes = [o.strip(" ,;") for o in re.split(r",|\s+e\s+|\s+ou\s+|\s+vs\.?\s+|\s+versus\s+", alvo)]
    opcoes = [o for o in opcoes if len(o) >= 2][:5]
    if not opcoes:
        return None
    etapas = [{"tipo": "pesquisar", "parametros": {"consulta": o}, "depende_de": []} for o in opcoes]
    pesquisas = list(range(len(etapas)))
    if wants_compare and len(opcoes) >= 2:
        etapas.append({"tipo": "comparar", "parametros": {}, "depende_de": pesquisas})
        base = [len(etapas) - 1]
    else:
        base = pesquisas
    titulo = " vs ".join(opcoes) if len(opcoes) > 1 else opcoes[0]
    if wants_report:
        etapas.append({"tipo": "relatorio", "parametros": {"titulo": titulo}, "depende_de": base})
    return titulo, etapas


def plan(pedido: str) -> tuple[str, list[dict]]:
    """Plano local quando o pedido é reconhecível; senão, o modelo planeja."""
    return heuristic_plan(pedido) or plan_with_model(pedido)


def plan_with_model(pedido: str) -> tuple[str, list[dict]]:
    from .qwen import _call_qwen

    resposta = _call_qwen(plan_prompt(), pedido[:1500], temperature=0.1, max_tokens=600)
    return parse_plan(resposta)


# --- Instância da sessão -----------------------------------------------------

_engine: TaskEngine | None = None
_engine_lock = threading.Lock()


def _default_available():
    from . import features
    from .servicos import betty_busy

    try:
        return features.should_run("tasks") and not betty_busy()
    except Exception:
        return False


def _default_notify(texto):
    try:
        from .servicos import notify_discord

        from .servicos import avatar_react

        b = _app()
        print(f"[Betty Tarefas] {texto}")
        avatar_react("happy" if "concluída" in texto else "sad", 3.0)
        notify_discord(f"📋 {texto}")
        b.responder(texto, personalizar=False)
    except Exception as error:
        print(f"[Betty Tarefas] {texto} ({error})")


def get_engine() -> TaskEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = TaskEngine(is_available=_default_available, notify=_default_notify)
        return _engine
