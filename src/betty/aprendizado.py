"""A Betty aprende com a experiência — sem mudar o próprio código.

O que é registrado (SQLite local em ``aprendizado.sqlite3``):
- uso de cada skill/ação do roteador (contagem e horário);
- comandos repetidos, como *assinatura* normalizada (minúsculas, sem acentos,
  números trocados por ``#``). Comandos de login/cadastro ou com tokens que
  parecem senha não são guardados;
- erros recorrentes (tipo do erro + assinatura);
- soluções que funcionaram, quando o usuário pede para lembrar delas.

O que é feito com isso:
- relatório das skills mais usadas e dos erros que se repetem;
- sugestões de automação (o mesmo comando, no mesmo horário, em dias diferentes);
- sugestão de horários para atividades de fundo (quando você costuma estar ausente).

Nada é aplicado sozinho: sugestões são só sugestões, e ``esquecer``/``reset``
desfazem aprendizados errados. ``learning`` no gerenciador (ou
``BETTY_LEARNING=0``) desliga o registro.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from .platform import betty_data_dir

MAX_SIGNATURE = 120
MIN_REPEATS = 3
MIN_DAYS = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS commands (
    signature TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0,
    ok INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0,
    last_used REAL, hours TEXT NOT NULL DEFAULT '{}', days TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS actions (
    name TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0, last_used REAL,
    hours TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS errors (
    kind TEXT NOT NULL, signature TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
    last_seen REAL, PRIMARY KEY (kind, signature)
);
CREATE TABLE IF NOT EXISTS solutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, problem TEXT NOT NULL, solution TEXT NOT NULL,
    created REAL NOT NULL, uses INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);
"""


def signature(comando: str) -> str | None:
    """Forma normalizada do comando, ou None se não deve ser guardado."""
    from .commands import normalize

    texto = normalize(comando)
    if not texto or texto.split(" ", 1)[0] in {"login", "cadastro", "senha"}:
        return None
    try:
        from .skills.typing.password import token_is_suspicious

        if any(token_is_suspicious(token) for token in comando.split()):
            return None
    except Exception:
        pass
    texto = re.sub(r"^(?:betty[, ]+)", "", texto)
    texto = re.sub(r"\d+", "#", texto)
    return texto[:MAX_SIGNATURE] or None


def _bump_hour(raw: str, hour: int) -> str:
    hours = json.loads(raw or "{}")
    hours[str(hour)] = hours.get(str(hour), 0) + 1
    return json.dumps(hours)


class Learner:
    def __init__(self, path: Path | str | None = None, *, clock=time.time, enabled=None):
        self.path = Path(path) if path else betty_data_dir() / "aprendizado.sqlite3"
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()
        self.clock = clock
        self._enabled = enabled

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled()
        if os.environ.get("BETTY_LEARNING", "1").strip().lower() in {"0", "false", "nao"}:
            return False
        try:
            from . import features

            return features.should_run("learning")
        except Exception:
            return True

    def _now_parts(self):
        now = self.clock()
        local = time.localtime(now)
        return now, local.tm_hour, time.strftime("%Y-%m-%d", local)

    # --- registro ---

    def record_command(self, comando: str, *, ok: bool, error: str | None = None) -> None:
        if not self.enabled():
            return
        sig = signature(comando)
        if sig is None:
            return
        now, hour, day = self._now_parts()
        with self._lock, self._db:
            row = self._db.execute("SELECT hours, days FROM commands WHERE signature = ?",
                                   (sig,)).fetchone()
            hours = _bump_hour(row["hours"] if row else "{}", hour)
            days = json.loads(row["days"]) if row else []
            if day not in days:
                days = (days + [day])[-30:]
            self._db.execute(
                "INSERT INTO commands (signature, count, ok, failed, last_used, hours, days)"
                " VALUES (?, 1, ?, ?, ?, ?, ?) ON CONFLICT(signature) DO UPDATE SET"
                " count = count + 1, ok = ok + excluded.ok, failed = failed + excluded.failed,"
                " last_used = excluded.last_used, hours = excluded.hours, days = excluded.days",
                (sig, int(ok), int(not ok), now, hours, json.dumps(days)),
            )
            if error:
                self._db.execute(
                    "INSERT INTO errors VALUES (?, ?, 1, ?) ON CONFLICT(kind, signature)"
                    " DO UPDATE SET count = count + 1, last_seen = excluded.last_seen",
                    (error[:80], sig, now),
                )

    def record_action(self, action: str) -> None:
        if not self.enabled():
            return
        name = re.split(r"[|\s]", action, maxsplit=1)[0][:60]
        now, hour, _ = self._now_parts()
        with self._lock, self._db:
            row = self._db.execute("SELECT hours FROM actions WHERE name = ?", (name,)).fetchone()
            self._db.execute(
                "INSERT INTO actions VALUES (?, 1, ?, ?) ON CONFLICT(name) DO UPDATE SET"
                " count = count + 1, last_used = excluded.last_used, hours = excluded.hours",
                (name, now, _bump_hour(row["hours"] if row else "{}", hour)),
            )

    def remember_solution(self, problem: str, solution: str) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "INSERT INTO solutions (problem, solution, created) VALUES (?, ?, ?)",
                (problem[:300], solution[:1000], self.clock()),
            ).lastrowid

    def find_solutions(self, problem: str, limit: int = 3) -> list[dict]:
        terms = [t for t in re.findall(r"\w{4,}", problem.casefold())]
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM solutions WHERE active = 1 ORDER BY uses DESC, created DESC"
            ).fetchall()
        scored = []
        for row in rows:
            texto = row["problem"].casefold()
            score = sum(1 for term in terms if term in texto)
            if score:
                scored.append((score, dict(row)))
        return [row for _, row in sorted(scored, key=lambda item: -item[0])[:limit]]

    # --- consultas ---

    def top_actions(self, limit: int = 5) -> list[tuple[str, int]]:
        with self._lock:
            return [(r["name"], r["count"]) for r in self._db.execute(
                "SELECT name, count FROM actions ORDER BY count DESC LIMIT ?", (limit,))]

    def recurring_errors(self, min_count: int = 3) -> list[tuple[str, str, int]]:
        with self._lock:
            return [(r["kind"], r["signature"], r["count"]) for r in self._db.execute(
                "SELECT * FROM errors WHERE count >= ? ORDER BY count DESC LIMIT 10", (min_count,))]

    def automation_suggestions(self) -> list[str]:
        """Comandos repetidos no mesmo horário em dias diferentes."""
        sugestoes = []
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM commands WHERE count >= ? AND failed < ok ORDER BY count DESC LIMIT 50",
                (MIN_REPEATS,),
            ).fetchall()
        for row in rows:
            days = json.loads(row["days"])
            hours = json.loads(row["hours"])
            if len(days) < MIN_DAYS or not hours:
                continue
            hour, count = max(hours.items(), key=lambda item: item[1])
            if count >= MIN_REPEATS:
                sugestoes.append(
                    f"Você costuma pedir \"{row['signature']}\" por volta das {int(hour):02d}h "
                    f"({count} vezes em {len(days)} dias). Quer que eu crie uma tarefa ou um "
                    "lembrete recorrente para isso?"
                )
        return sugestoes[:5]

    def usage_by_hour(self) -> dict[int, int]:
        total: dict[int, int] = {}
        with self._lock:
            for row in self._db.execute("SELECT hours FROM actions"):
                for hour, count in json.loads(row["hours"]).items():
                    total[int(hour)] = total.get(int(hour), 0) + count
        return total

    def quiet_hours(self, max_hours: int = 6) -> list[int]:
        """Horas em que você menos usa a Betty (boas para tarefas de fundo)."""
        usage = self.usage_by_hour()
        if sum(usage.values()) < 30:
            return []
        return sorted(sorted(range(24), key=lambda hour: usage.get(hour, 0))[:max_hours])

    def usually_active(self, hour: int | None = None) -> bool:
        usage = self.usage_by_hour()
        total = sum(usage.values())
        if total < 30:
            return False
        hour = time.localtime(self.clock()).tm_hour if hour is None else hour
        return usage.get(hour, 0) >= 1.5 * total / 24

    def report(self) -> str:
        partes = []
        top = self.top_actions()
        if top:
            partes.append("Skills mais usadas: " + ", ".join(f"{n} ({c})" for n, c in top))
        erros = self.recurring_errors()
        if erros:
            partes.append("Erros que se repetem: " + "; ".join(
                f"{kind} em \"{sig}\" ({count}x)" for kind, sig, count in erros[:3]))
        quietas = self.quiet_hours()
        if quietas:
            partes.append("Horários em que você quase não me usa: "
                          + ", ".join(f"{h:02d}h" for h in quietas))
        sugestoes = self.automation_suggestions()
        if sugestoes:
            partes.append("Sugestão: " + sugestoes[0])
        return ". ".join(partes) + "." if partes else "Ainda não aprendi padrões suficientes."

    # --- desfazer ---

    def forget(self, texto: str) -> int:
        sig = signature(texto) or texto.casefold().strip()
        with self._lock, self._db:
            removed = self._db.execute("DELETE FROM commands WHERE signature = ?", (sig,)).rowcount
            removed += self._db.execute("DELETE FROM errors WHERE signature = ?", (sig,)).rowcount
            removed += self._db.execute(
                "UPDATE solutions SET active = 0 WHERE problem LIKE ?", (f"%{texto[:80]}%",)
            ).rowcount
        return removed

    def reset(self) -> None:
        with self._lock, self._db:
            for table in ("commands", "actions", "errors", "solutions"):
                self._db.execute(f"DELETE FROM {table}")


_learner: Learner | None = None
_learner_lock = threading.Lock()


def active_learner() -> Learner | None:
    """O aprendizado da sessão, só se já foi aberto (por ``run``/``get_learner``).

    Evita que testes ou usos avulsos criem o banco na pasta de dados real.
    """
    return _learner


def get_learner() -> Learner:
    global _learner
    with _learner_lock:
        if _learner is None:
            _learner = Learner()
        return _learner
