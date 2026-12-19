import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from betty import cli, health, memory, memory_store
from betty.memory_store import MemoryStore
from betty.skills import registry


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.store = MemoryStore(":memory:", clock=self.clock)

    def tearDown(self):
        self.store.close()

    def test_schema_is_migrated_to_latest_version(self):
        self.assertEqual(self.store.schema_version(), memory_store.SCHEMA_VERSION)

    def test_migration_preserves_data_from_v1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.db"
            db = sqlite3.connect(path)
            db.executescript(memory_store._MIGRATIONS[1])
            db.execute(
                "INSERT INTO memories(kind, content, created_at, updated_at) VALUES "
                "('semantic', 'nome: Ana', 1, 1)"
            )
            db.execute("PRAGMA user_version = 1")
            db.commit()
            db.close()
            store = MemoryStore(path, clock=self.clock)
            self.assertEqual(store.schema_version(), memory_store.SCHEMA_VERSION)
            self.assertEqual([r.content for r in store.active()], ["nome: Ana"])
            store.close()

    def test_recall_ranks_relevant_memories(self):
        self.store.remember("preference", "editor favorito: VS Code", key="editor")
        self.store.remember("semantic", "nome: Ana", key="nome")
        self.store.remember("project", "Betty: assistente em Python")
        results = self.store.recall("qual é o meu editor favorito?")
        self.assertEqual(results[0].content, "editor favorito: VS Code")
        self.assertEqual(self.store.recall("isso é"), [])  # só stopwords

    def test_contradiction_supersedes_previous_value_and_is_reported(self):
        self.store.remember("preference", "editor favorito: Vim", key="editor")
        self.clock.now += 10
        record, conflict = self.store.remember("preference", "editor favorito: VS Code", key="editor")
        self.assertIsNotNone(conflict)
        self.assertEqual(conflict.previous.content, "editor favorito: Vim")
        self.assertEqual(self.store.by_key("editor").id, record.id)
        self.assertEqual(len(self.store.history("editor")), 2)
        self.assertEqual(len(self.store.conflicts()), 1)

    def test_same_value_does_not_create_conflict(self):
        self.store.remember("semantic", "nome: Ana", key="nome")
        _record, conflict = self.store.remember("semantic", "Nome: ana", key="nome")
        self.assertIsNone(conflict)
        self.assertEqual(len(self.store.active()), 1)

    def test_episodic_memories_expire_unless_kept(self):
        a, _ = self.store.remember("episodic", "lembrete de dentista disparou")
        b, _ = self.store.remember("episodic", "descobri algo sobre Rust")
        self.store.keep(b.id)
        self.clock.now += memory_store.DEFAULT_EPISODIC_TTL - 3600
        self.assertEqual([r.id for r in self.store.expiring()], [a.id])
        self.clock.now += 7200
        self.assertEqual(self.store.purge_expired(), 1)
        self.assertEqual([r.id for r in self.store.active()], [b.id])

    def test_consolidate_merges_duplicates(self):
        self.store.remember("semantic", "gosta de café")
        self.store.remember("semantic", "Gosta de café")
        self.assertEqual(self.store.consolidate(), 1)
        self.assertEqual(len(self.store.active()), 1)

    def test_legacy_import_is_idempotent_and_skips_internal_keys(self):
        legacy = {"nome": "Ana", "editor_favorito": "VS Code", "autonomy:state": {"x": 1}}
        self.assertEqual(self.store.import_legacy(legacy), 2)
        self.assertEqual(self.store.import_legacy(legacy), 0)
        kinds = {r.key: r.kind for r in self.store.active()}
        self.assertEqual(kinds, {"nome": "semantic", "editor_favorito": "preference"})

    def test_save_memory_mirrors_only_when_store_is_open(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(memory, "MEMORY_FILE", Path(tmp) / "memory.json"), \
                patch("betty.sync_service.enqueue_upsert", create=True):
            with patch.object(memory_store, "_store", None):
                memory.save_memory("cor", "azul")
            with patch.object(memory_store, "_store", self.store):
                memory.save_memory("cor", "verde")
                memory.save_memory("autonomy:x", "ignorado")
        self.assertEqual([r.content for r in self.store.active()], ["cor: verde"])

    def test_memory_context_is_empty_until_store_opens(self):
        with patch.object(memory_store, "_store", None):
            self.assertEqual(memory_store.memory_context("editor"), "")
        self.store.remember("preference", "editor favorito: VS Code", key="editor")
        with patch.object(memory_store, "_store", self.store):
            self.assertIn("VS Code", memory_store.memory_context("editor"))


class RegistryTests(unittest.TestCase):
    def test_skill_decorator_registers_spec(self):
        @registry.skill("teste.ola", permission=registry.CONFIRM, category="teste")
        def ola():
            """Diz olá."""
            return "olá"

        spec = registry.get_skill("teste.ola")
        self.assertEqual(spec.description, "Diz olá.")
        self.assertIn(spec, registry.registered_skills())
        with self.assertRaises(registry.PermissionDenied):
            registry.check_permission(spec, origin="local", is_owner=True, confirmed=False)
        registry.check_permission(spec, origin="local", is_owner=True, confirmed=True)

    def test_owner_only_and_remote_restrictions(self):
        owner = registry.SkillSpec("x", lambda: None, permission=registry.OWNER_ONLY)
        with self.assertRaises(registry.PermissionDenied):
            registry.check_permission(owner, origin="remote", is_owner=False, confirmed=True)
        confirm = registry.SkillSpec("y", lambda: None, permission=registry.CONFIRM)
        with self.assertRaises(registry.PermissionDenied):
            registry.check_permission(confirm, origin="remote", is_owner=False, confirmed=True)

    def test_run_safely_logs_and_returns_default(self):
        with patch("betty.app_logging.log_event") as log:
            result = registry.run_safely("quebra", lambda: 1 / 0, default="fallback")
        self.assertEqual(result, "fallback")
        self.assertEqual(log.call_args.args[0], "skill_failed")
        self.assertEqual(log.call_args.kwargs["error"], "ZeroDivisionError")

    def test_safe_thread_restarts_after_crash_then_finishes(self):
        calls = []
        done = threading.Event()

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise RuntimeError("falhou")
            done.set()

        with patch("builtins.print"), patch("betty.app_logging.log_event"):
            thread = registry.safe_thread(flaky, name="flaky", sleep=lambda _s: None)
            thread.join(2)
        self.assertTrue(done.is_set())
        self.assertEqual(len(calls), 3)

    def test_safe_thread_gives_up_after_max_restarts(self):
        calls = []

        def always_fails():
            calls.append(1)
            raise RuntimeError("sempre")

        with patch("builtins.print"), patch("betty.app_logging.log_event"):
            thread = registry.safe_thread(
                always_fails, name="ruim", max_restarts=2, sleep=lambda _s: None
            )
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(calls), 3)


class BackupTests(unittest.TestCase):
    def test_backup_and_restore_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            mem_file = tmp / "memory.json"
            agenda_file = tmp / "agenda.json"
            mem_file.write_text(json.dumps({"nome": "Ana"}), encoding="utf-8")
            agenda_file.write_text(json.dumps([{"title": "dentista"}]), encoding="utf-8")
            store = MemoryStore(tmp / "m.db")
            store.remember("preference", "editor favorito: VS Code", key="editor")
            files = {"memory.json": mem_file, "agenda.json": agenda_file}
            with patch.object(cli, "_legacy_files", return_value=files), \
                    patch.dict("os.environ", {"BETTY_DATA_DIR": str(tmp / "dados")}):
                archive = cli.create_backup(tmp / "backups", store=store)
                with zipfile.ZipFile(archive) as z:
                    self.assertIn("manifest.json", z.namelist())
                mem_file.write_text(json.dumps({"nome": "Outro"}), encoding="utf-8")
                store.remember("semantic", "algo novo")
                restored = cli.restore_backup(archive, store=store)
            self.assertEqual(set(restored),
                             {"memory.json", "agenda.json", "memories.json", "memory_graph.json"})
            self.assertEqual(json.loads(mem_file.read_text())["nome"], "Ana")
            self.assertEqual([r.content for r in store.active()], ["editor favorito: VS Code"])
            store.close()

    def test_dispatch_ignores_unknown_arguments(self):
        self.assertIsNone(cli.dispatch([]))
        self.assertIsNone(cli.dispatch(["--algo"]))


class HealthTests(unittest.TestCase):
    def test_ollama_down_is_reported_as_failure(self):
        with patch.object(health, "ollama_models", return_value=None):
            self.assertEqual(health.check_ollama().status, health.FAIL)
            self.assertTrue(all(c.status == health.WARN for c in health.check_models()))

    def test_missing_model_is_failure_with_hint(self):
        with patch.object(health, "ollama_models", return_value=["qwen2.5:3b"]):
            checks = {c.name: c for c in health.check_models()}
        self.assertEqual(checks["Modelo qwen2.5:3b"].status, health.OK)
        self.assertEqual(checks["Modelo moondream:latest"].status, health.FAIL)
        self.assertIn("ollama pull", checks["Modelo moondream:latest"].hint)

    def test_system_metrics_are_percentages(self):
        cpu = health.cpu_percent(interval=0.01)
        ram = health.memory_percent()
        for value in (cpu, ram):
            if value is not None:
                self.assertGreaterEqual(value, 0)
                self.assertLessEqual(value, 100)

    def test_typing_suggestion_never_uses_remote_ollama(self):
        from betty import qwen

        with patch.dict("os.environ", {"BETTY_OLLAMA_HOST": "http://10.0.0.5:11434"}), \
                patch.object(qwen, "_call_qwen") as call:
            self.assertIsNone(qwen.sugerir_durante_digitacao("um texto qualquer"))
        call.assert_not_called()
        with patch.dict("os.environ", {"BETTY_OLLAMA_HOST": "http://127.0.0.1:11434"}), \
                patch.object(qwen, "_call_qwen", return_value="NADA"):
            self.assertIsNone(qwen.sugerir_durante_digitacao("um texto qualquer"))


class DiscordFormattingTests(unittest.TestCase):
    def test_reminders_and_channel_history_are_separate(self):
        try:
            from betty.skills import discordia
        except ImportError:
            self.skipTest("discord.py ausente")
        text = discordia.format_reminders(
            [{"due_at": "2026-12-19T09:00:00", "title": "dentista"}]
        )
        self.assertIn("2026-12-19 09:00 — dentista", text)
        self.assertEqual(discordia.format_reminders([]), "Nenhum lembrete pendente.")
        self.assertIsNot(discordia._channel_history(1), discordia._channel_history(2))
        self.assertIs(discordia._channel_history(1), discordia._channel_history(1))


if __name__ == "__main__":
    unittest.main()
