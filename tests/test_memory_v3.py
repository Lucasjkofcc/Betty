import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betty import memory_store
from betty.memory_store import MemoryStore, ttl_for


class MemoryV3Tests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_schema_is_v3_and_procedural_kind_exists(self):
        self.assertEqual(self.store.schema_version(), 3)
        record, _ = self.store.remember("procedural", "para limpar o cache, rode betty doctor --reparar")
        self.assertEqual(record.kind, "procedural")
        self.assertIsNone(record.expires_at)

    def test_relations_and_related_lookup(self):
        record, _ = self.store.remember("semantic", "Ana trabalha no projeto Betty")
        self.store.relate("Ana", "trabalha", "Betty", source_type="pessoa", target_type="projeto",
                          memory_id=record.id)
        self.store.link(record.id, "Ana", "pessoa")
        info = self.store.related("ana")  # sem diferenciar maiúsculas
        self.assertEqual(info["entidade"]["type"], "pessoa")
        self.assertEqual(info["relacoes"], [{"origem": "Ana", "relacao": "trabalha", "destino": "Betty"}])
        self.assertEqual([m.content for m in info["memorias"]], ["Ana trabalha no projeto Betty"])
        # relação repetida não duplica
        self.store.relate("Ana", "trabalha", "Betty")
        self.assertEqual(len(self.store.related("Ana")["relacoes"]), 1)

    def test_auto_link_people_and_projects(self):
        self.store.remember("episodic", "Meu irmão Pedro começou o projeto Atlas")
        names = {(e["name"], e["type"]) for e in self.store.entities()}
        self.assertIn(("Pedro", "pessoa"), names)
        self.assertIn(("Atlas", "projeto"), names)

    def test_recall_uses_entity_links(self):
        record, _ = self.store.remember("semantic", "gosta de café sem açúcar")
        self.store.link(record.id, "Ana", "pessoa")
        self.assertEqual([r.id for r in self.store.recall("o que a Ana prefere?")], [record.id])

    def test_forgotten_memories_leave_related(self):
        record, _ = self.store.remember("semantic", "Ana mora em Recife")
        self.store.link(record.id, "Ana", "pessoa")
        self.store.forget(record.id)
        self.assertEqual(self.store.related("Ana")["memorias"], [])

    def test_ttl_is_configurable_per_kind(self):
        self.assertEqual(ttl_for("episodic", {}), memory_store.DEFAULT_EPISODIC_TTL)
        self.assertIsNone(ttl_for("semantic", {}))
        self.assertEqual(ttl_for("episodic", {"BETTY_MEMORY_EPISODIC_DAYS": "2"}), 2 * 86400)
        self.assertIsNone(ttl_for("episodic", {"BETTY_MEMORY_EPISODIC_DAYS": "0"}))
        self.assertEqual(ttl_for("project", {"BETTY_MEMORY_PROJECT_DAYS": "1"}), 86400)
        with patch.dict("os.environ", {"BETTY_MEMORY_SEMANTIC_DAYS": "1"}):
            record, _ = self.store.remember("semantic", "fato temporário")
        self.assertAlmostEqual(record.expires_at - record.created_at, 86400, delta=1)

    def test_graph_export_import_roundtrip(self):
        record, _ = self.store.remember("semantic", "Ana trabalha no projeto Betty")
        self.store.relate("Ana", "trabalha", "Betty", memory_id=record.id)
        graph = self.store.export_graph()
        other = MemoryStore(":memory:")
        try:
            other.import_records(self.store.export_records())
            other.import_graph(graph)
            self.assertEqual(len(other.related("Ana")["relacoes"]), 1)
        finally:
            other.close()

    def test_migrates_v2_database_without_losing_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            db = sqlite3.connect(path)
            for version in (1, 2):
                db.executescript(memory_store._MIGRATIONS[version])
            db.execute("PRAGMA user_version = 2")
            db.execute("INSERT INTO memories (kind, content, source, confidence, created_at, updated_at)"
                       " VALUES ('semantic', 'dado antigo', 'user', 1.0, 0, 0)")
            db.commit()
            db.close()
            store = MemoryStore(path)
            try:
                self.assertEqual(store.schema_version(), 3)
                self.assertEqual([r.content for r in store.active()], ["dado antigo"])
                self.assertEqual(store.entities(), [])
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
