"""Memória estruturada v2 (SQLite), complementar ao ``memory.json``.

Tipos de memória:
- ``episodic``: acontecimentos ("lembrete X disparou", "descobri Y");
- ``semantic``: conhecimentos e fatos ("nome: Ana");
- ``preference``: preferências ("editor favorito: VS Code");
- ``project``: projetos em andamento;
- ``procedural``: como fazer algo ("para resolver X, faça Y").

v3: entidades (pessoas, projetos, lugares, coisas) e relações entre elas
("Ana — trabalha em — projeto Betty"), ligadas às memórias de onde vieram;
expiração configurável por tipo (``BETTY_MEMORY_<TIPO>_DAYS``, por exemplo
``BETTY_MEMORY_EPISODIC_DAYS=30``; ``0`` = nunca expira).

Recursos: recuperação por relevância (palavras + recência + confiança),
detecção de contradições por chave (a versão antiga fica "superada", não é
apagada), expiração com controle do usuário, consolidação de duplicatas,
migrações versionadas e exportação/importação para backup.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

KINDS = ("episodic", "semantic", "preference", "project", "procedural")
ENTITY_TYPES = ("pessoa", "projeto", "lugar", "coisa")
SCHEMA_VERSION = 3
DEFAULT_EPISODIC_TTL = 90 * 24 * 3600

_STOPWORDS = frozenset(
    "a o as os um uma de da do das dos em na no nas nos por para pra com sem e ou que "
    "se é eu tu ele ela você voce me te meu minha seu sua isso isto qual quais como "
    "quando onde quem sobre mais muito já ja não nao sim".split()
)


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    kind: str
    key: str | None
    content: str
    source: str
    confidence: float
    created_at: float
    updated_at: float
    expires_at: float | None
    superseded_by: int | None

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass(frozen=True)
class Conflict:
    key: str
    previous: MemoryRecord
    current: MemoryRecord


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


def _terms(text: str) -> set[str]:
    return {
        word for word in re.findall(r"[a-z0-9]{2,}", _normalize(text))
        if word not in _STOPWORDS
    }


# Cada migração leva o banco da versão N-1 para N.
_MIGRATIONS: dict[int, str] = {
    1: """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            key TEXT,
            content TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'user',
            confidence REAL NOT NULL DEFAULT 1.0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            expires_at REAL,
            superseded_by INTEGER
        );
        CREATE INDEX IF NOT EXISTS memories_key ON memories(key);
        CREATE INDEX IF NOT EXISTS memories_kind ON memories(kind);
        CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT);
    """,
    2: """
        ALTER TABLE memories ADD COLUMN deleted_at REAL;
        CREATE INDEX IF NOT EXISTS memories_active ON memories(deleted_at, superseded_by);
    """,
    3: """
        CREATE TABLE IF NOT EXISTS entities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            normalized TEXT NOT NULL UNIQUE,
            type TEXT NOT NULL DEFAULT 'coisa',
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_entities (
            memory_id INTEGER NOT NULL,
            entity_id INTEGER NOT NULL,
            PRIMARY KEY (memory_id, entity_id)
        );
        CREATE TABLE IF NOT EXISTS relations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            relation TEXT NOT NULL,
            target_id INTEGER NOT NULL,
            memory_id INTEGER,
            created_at REAL NOT NULL,
            UNIQUE (source_id, relation, target_id)
        );
    """,
}


def ttl_for(kind: str, environ=None) -> float | None:
    """Expiração do tipo em segundos (None = nunca), configurável por variável."""
    import os

    environ = os.environ if environ is None else environ
    raw = environ.get(f"BETTY_MEMORY_{kind.upper()}_DAYS", "").strip()
    if raw:
        try:
            days = float(raw)
        except ValueError:
            days = None
        else:
            return days * 86400 if days > 0 else None
    return DEFAULT_EPISODIC_TTL if kind == "episodic" else None


_PERSON_HINT = re.compile(
    r"\b(?i:meu|minha)\s+(?i:amig[oa]|irm[aã]o?|m[aã]e|pai|chefe|namorad[oa]|espos[oa]|"
    r"colega|prim[oa]|ti[oa]|filh[oa])\s+(?:se chama\s+|é\s+)?([A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+)"
)
_PROJECT_HINT = re.compile(r"\bprojeto\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇ0-9][\w\-À-ÿ]*)")


class MemoryStore:
    def __init__(self, path: Path | str | None = None, *, clock=time.time) -> None:
        if path is None:
            from .platform import betty_data_dir

            path = betty_data_dir() / "memory.db"
        self.path = Path(path) if str(path) != ":memory:" else path
        self.clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self.migrate()

    # -- esquema ----------------------------------------------------------
    def schema_version(self) -> int:
        return int(self._db.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        with self._lock:
            current = self.schema_version()
            for version in range(current + 1, SCHEMA_VERSION + 1):
                with self._db:
                    self._db.executescript(_MIGRATIONS[version])
                    self._db.execute(f"PRAGMA user_version = {version}")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- escrita ----------------------------------------------------------
    def remember(
        self,
        kind: str,
        content: str,
        *,
        key: str | None = None,
        source: str = "user",
        confidence: float = 1.0,
        ttl: float | None = None,
    ) -> tuple[MemoryRecord, Conflict | None]:
        """Guarda uma memória. Com ``key``, a versão anterior diferente é superada."""
        if kind not in KINDS:
            raise ValueError(f"tipo de memória inválido: {kind}")
        content = content.strip()
        if not content:
            raise ValueError("memória vazia")
        if ttl is None:
            ttl = ttl_for(kind)
        now = self.clock()
        expires = now + ttl if ttl else None
        with self._lock, self._db:
            previous = None
            if key:
                previous = self._active_by_key(key)
                if previous is not None and _normalize(previous.content) == _normalize(content):
                    self._db.execute(
                        "UPDATE memories SET updated_at=?, confidence=MAX(confidence, ?) WHERE id=?",
                        (now, confidence, previous.id),
                    )
                    return self.get(previous.id), None
            cursor = self._db.execute(
                "INSERT INTO memories(kind, key, content, source, confidence, created_at,"
                " updated_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
                (kind, key, content, source, float(confidence), now, now, expires),
            )
            record = self.get(cursor.lastrowid)
            self._auto_link(record)
            conflict = None
            if previous is not None:
                self._db.execute(
                    "UPDATE memories SET superseded_by=? WHERE id=?", (record.id, previous.id)
                )
                conflict = Conflict(key, self.get(previous.id), record)
            return record, conflict

    def forget(self, memory_id: int) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "UPDATE memories SET deleted_at=? WHERE id=? AND deleted_at IS NULL",
                (self.clock(), memory_id),
            )
            return cursor.rowcount > 0

    def forget_key(self, key: str) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "UPDATE memories SET deleted_at=? WHERE key=? AND deleted_at IS NULL",
                (self.clock(), key),
            ).rowcount

    def keep(self, memory_id: int) -> bool:
        """O usuário pede para não esquecer: remove a expiração."""
        with self._lock, self._db:
            return self._db.execute(
                "UPDATE memories SET expires_at=NULL WHERE id=?", (memory_id,)
            ).rowcount > 0

    # -- leitura ----------------------------------------------------------
    def _row(self, row) -> MemoryRecord:
        return MemoryRecord(
            id=row["id"], kind=row["kind"], key=row["key"], content=row["content"],
            source=row["source"], confidence=row["confidence"],
            created_at=row["created_at"], updated_at=row["updated_at"],
            expires_at=row["expires_at"], superseded_by=row["superseded_by"],
        )

    def get(self, memory_id: int) -> MemoryRecord | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
        return self._row(row) if row else None

    def _active_clause(self) -> str:
        return (
            "deleted_at IS NULL AND superseded_by IS NULL "
            "AND (expires_at IS NULL OR expires_at > ?)"
        )

    def _active_by_key(self, key: str) -> MemoryRecord | None:
        row = self._db.execute(
            f"SELECT * FROM memories WHERE key=? AND {self._active_clause()} "
            "ORDER BY updated_at DESC LIMIT 1",
            (key, self.clock()),
        ).fetchone()
        return self._row(row) if row else None

    def by_key(self, key: str) -> MemoryRecord | None:
        with self._lock:
            return self._active_by_key(key)

    def active(self, kinds: tuple[str, ...] | None = None) -> list[MemoryRecord]:
        query = f"SELECT * FROM memories WHERE {self._active_clause()}"
        params: list = [self.clock()]
        if kinds:
            query += f" AND kind IN ({','.join('?' * len(kinds))})"
            params.extend(kinds)
        query += " ORDER BY updated_at DESC"
        with self._lock:
            return [self._row(row) for row in self._db.execute(query, params)]

    def recall(
        self, query: str, *, limit: int = 5, kinds: tuple[str, ...] | None = None
    ) -> list[MemoryRecord]:
        """Memórias mais relevantes para ``query`` (palavras em comum, recência, confiança)."""
        terms = _terms(query)
        if not terms:
            return []
        now = self.clock()
        linked = self._memories_for_entities(terms)
        scored = []
        for record in self.active(kinds):
            words = _terms(f"{record.key or ''} {record.content}")
            overlap = len(terms & words) + (1 if record.id in linked else 0)
            if not overlap:
                continue
            age_days = max(0.0, (now - record.updated_at) / 86400)
            recency = 1.0 / (1.0 + age_days / 30)
            score = overlap + 0.5 * recency + 0.5 * record.confidence
            if record.kind in ("preference", "semantic"):
                score += 0.25
            scored.append((score, record))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [record for _score, record in scored[:limit]]

    def context_for(self, query: str, *, limit: int = 5, max_chars: int = 900) -> str:
        lines = []
        size = 0
        for record in self.recall(query, limit=limit):
            line = f"- ({record.kind}) {record.content}"
            if size + len(line) > max_chars:
                break
            lines.append(line)
            size += len(line)
        return "\n".join(lines)

    def history(self, key: str) -> list[MemoryRecord]:
        """Todas as versões de uma chave, incluindo as superadas (contradições)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM memories WHERE key=? AND deleted_at IS NULL ORDER BY created_at",
                (key,),
            ).fetchall()
        return [self._row(row) for row in rows]

    def conflicts(self) -> list[Conflict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT old.id AS old_id, new.id AS new_id, old.key AS key FROM memories old "
                "JOIN memories new ON old.superseded_by = new.id "
                "WHERE old.deleted_at IS NULL AND new.deleted_at IS NULL"
            ).fetchall()
        return [Conflict(row["key"], self.get(row["old_id"]), self.get(row["new_id"])) for row in rows]

    # -- manutenção -------------------------------------------------------
    def expiring(self, within: float = 7 * 24 * 3600) -> list[MemoryRecord]:
        now = self.clock()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM memories WHERE deleted_at IS NULL AND superseded_by IS NULL "
                "AND expires_at IS NOT NULL AND expires_at > ? AND expires_at <= ?",
                (now, now + within),
            ).fetchall()
        return [self._row(row) for row in rows]

    def purge_expired(self) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "UPDATE memories SET deleted_at=? WHERE deleted_at IS NULL "
                "AND expires_at IS NOT NULL AND expires_at <= ?",
                (self.clock(), self.clock()),
            ).rowcount

    def consolidate(self) -> int:
        """Junta memórias ativas duplicadas (mesmo tipo e conteúdo). Retorna quantas saíram."""
        removed = 0
        seen: dict[tuple[str, str], MemoryRecord] = {}
        for record in sorted(self.active(), key=lambda item: item.created_at):
            signature = (record.kind, _normalize(record.content))
            keeper = seen.get(signature)
            if keeper is None:
                seen[signature] = record
                continue
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE memories SET confidence=MIN(1.0, confidence + 0.1), updated_at=? "
                    "WHERE id=?",
                    (max(keeper.updated_at, record.updated_at), keeper.id),
                )
            self.forget(record.id)
            removed += 1
        return removed

    # -- entidades e relações (v3) ---------------------------------------
    def entity(self, name: str, type_: str = "coisa") -> int:
        name = name.strip()
        if not name:
            raise ValueError("entidade sem nome")
        if type_ not in ENTITY_TYPES:
            type_ = "coisa"
        normalized = _normalize(name)
        with self._lock, self._db:
            row = self._db.execute("SELECT id, type FROM entities WHERE normalized=?",
                                   (normalized,)).fetchone()
            if row:
                if row["type"] == "coisa" and type_ != "coisa":
                    self._db.execute("UPDATE entities SET type=? WHERE id=?", (type_, row["id"]))
                return row["id"]
            return self._db.execute(
                "INSERT INTO entities(name, normalized, type, created_at) VALUES (?,?,?,?)",
                (name, normalized, type_, self.clock()),
            ).lastrowid

    def link(self, memory_id: int, name: str, type_: str = "coisa") -> int:
        entity_id = self.entity(name, type_)
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO memory_entities VALUES (?, ?)",
                             (memory_id, entity_id))
        return entity_id

    def relate(self, source: str, relation: str, target: str, *, source_type: str = "coisa",
               target_type: str = "coisa", memory_id: int | None = None) -> int:
        a, b = self.entity(source, source_type), self.entity(target, target_type)
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO relations(source_id, relation, target_id, memory_id, created_at)"
                " VALUES (?,?,?,?,?)", (a, relation.strip()[:60], b, memory_id, self.clock()),
            )
            return self._db.execute(
                "SELECT id FROM relations WHERE source_id=? AND relation=? AND target_id=?",
                (a, relation.strip()[:60], b),
            ).fetchone()[0]

    def _auto_link(self, record: MemoryRecord) -> None:
        for match in _PERSON_HINT.finditer(record.content):
            self.link(record.id, match.group(1), "pessoa")
        for match in _PROJECT_HINT.finditer(record.content):
            self.link(record.id, match.group(1), "projeto")
        if record.kind == "project" and record.key:
            self.link(record.id, record.key, "projeto")

    def _memories_for_entities(self, terms: set[str]) -> set[int]:
        """Memórias ligadas a entidades cujo nome aparece na consulta."""
        if not terms:
            return set()
        with self._lock:
            rows = self._db.execute("SELECT id, normalized FROM entities").fetchall()
            ids = [row["id"] for row in rows if _terms(row["normalized"]) & terms]
            if not ids:
                return set()
            return {r[0] for r in self._db.execute(
                f"SELECT memory_id FROM memory_entities WHERE entity_id IN ({','.join('?' * len(ids))})",
                ids)}

    def entities(self, type_: str | None = None) -> list[dict]:
        query, params = "SELECT * FROM entities", ()
        if type_:
            query, params = query + " WHERE type=?", (type_,)
        with self._lock:
            return [dict(row) for row in self._db.execute(query + " ORDER BY name", params)]

    def related(self, name: str) -> dict:
        """Memórias e relações de uma entidade (pessoa, projeto...)."""
        normalized = _normalize(name.strip())
        with self._lock:
            row = self._db.execute("SELECT * FROM entities WHERE normalized=?", (normalized,)).fetchone()
            if row is None:
                return {"entidade": None, "memorias": [], "relacoes": []}
            memory_ids = [r[0] for r in self._db.execute(
                "SELECT memory_id FROM memory_entities WHERE entity_id=?", (row["id"],))]
            relations = self._db.execute(
                "SELECT s.name AS origem, r.relation AS relacao, t.name AS destino FROM relations r "
                "JOIN entities s ON s.id = r.source_id JOIN entities t ON t.id = r.target_id "
                "WHERE r.source_id=? OR r.target_id=?", (row["id"], row["id"]),
            ).fetchall()
        active_ids = {record.id for record in self.active()}
        return {
            "entidade": dict(row),
            "memorias": [self.get(mid) for mid in memory_ids if mid in active_ids],
            "relacoes": [dict(r) for r in relations],
        }

    def export_graph(self) -> dict:
        with self._lock:
            return {table: [dict(r) for r in self._db.execute(f"SELECT * FROM {table}")]
                    for table in ("entities", "memory_entities", "relations")}

    def import_graph(self, graph: dict) -> None:
        with self._lock, self._db:
            for table in ("entities", "memory_entities", "relations"):
                rows = graph.get(table) or []
                self._db.execute(f"DELETE FROM {table}")
                for row in rows:
                    columns = list(row)
                    self._db.execute(
                        f"INSERT INTO {table}({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
                        tuple(row[c] for c in columns),
                    )

    # -- migração do memory.json e backup ---------------------------------
    def _meta(self, name: str) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, name: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO meta(name, value) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, value),
        )

    def import_legacy(self, legacy: dict) -> int:
        """Importa fatos do memory.json (uma vez). Chaves internas são ignoradas."""
        with self._lock:
            if self._meta("legacy_imported"):
                return 0
        count = 0
        for key, value in legacy.items():
            if str(key).startswith("autonomy:") or not isinstance(value, (str, int, float)):
                continue
            kind = "preference" if "favorit" in str(key) or "prefer" in str(key) else "semantic"
            self.remember(kind, f"{key}: {value}", key=str(key), source="memory.json")
            count += 1
        with self._lock, self._db:
            self._set_meta("legacy_imported", str(self.clock()))
        return count

    def export_records(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM memories ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def import_records(self, records: list[dict]) -> int:
        columns = (
            "id", "kind", "key", "content", "source", "confidence", "created_at",
            "updated_at", "expires_at", "superseded_by", "deleted_at",
        )
        with self._lock, self._db:
            self._db.execute("DELETE FROM memories")
            for record in records:
                self._db.execute(
                    f"INSERT INTO memories({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
                    tuple(record.get(column) for column in columns),
                )
        return len(records)


_store: MemoryStore | None = None
_store_lock = threading.Lock()


def get_store() -> MemoryStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = MemoryStore()
            try:
                from .memory import load_memory

                _store.import_legacy(load_memory())
            except (OSError, ValueError, json.JSONDecodeError):
                pass
        return _store


def memory_context(query: str) -> str:
    """Contexto de memória para prompts; vazio se a memória ainda não foi aberta."""
    store = _store
    if store is None:
        return ""
    try:
        return store.context_for(query)
    except (OSError, sqlite3.Error, ValueError):
        return ""
