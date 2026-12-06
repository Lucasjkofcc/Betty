import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betty.config import SupabaseConfig, supabase_config
from betty.skills.agenda import AGENDA_FILE, create_reminder, complete_reminder
from betty.supabase import SupabaseClient, SupabaseError, SupabaseAuthError
from betty.sync import SyncEngine
import betty.sync_service as sync_service


class SupabaseConfigurationTests(unittest.TestCase):
    def test_missing_configuration_is_clear(self):
        with patch.dict(
            "os.environ",
            {},
            clear=True,
        ):
            with patch("betty.config.load_dotenv"):
                with self.assertRaisesRegex(SupabaseError, "Configure"):
                    SupabaseClient(timeout=0.1)

    def test_publishable_key_is_accepted(self):
        with patch.dict(
            "os.environ",
            {
                "BETTY_SUPABASE_URL": "https://example.supabase.co",
                "BETTY_SUPABASE_ANON_KEY": "sb_publishable_test",
            },
            clear=True,
        ):
            config = supabase_config()
            self.assertEqual("https://example.supabase.co", config.url)

    def test_service_role_key_is_rejected(self):
        with patch.dict(
            "os.environ",
            {
                "BETTY_SUPABASE_URL": "https://example.supabase.co",
                "BETTY_SUPABASE_ANON_KEY": "service_role_secret",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "publishable"):
                supabase_config()


class ShutdownSyncTests(unittest.TestCase):
    def test_enqueue_requests_existing_sync_thread_without_new_thread(self):
        engine = unittest.mock.Mock()
        with (
            patch.object(sync_service, "get_sync", return_value=(None, engine)),
            patch.object(sync_service, "request_sync") as request_sync,
        ):
            sync_service.enqueue_upsert(
                "betty_agenda",
                "stable-id",
                {"id": "stable-id", "title": "tomar agua"},
            )
        engine.enqueue_upsert.assert_called_once()
        request_sync.assert_called_once_with()

    def test_shutdown_performs_full_sync_and_closes_resources(self):
        client = unittest.mock.Mock()
        client.is_connected.return_value = True
        client.internet_available.return_value = True
        client.close = unittest.mock.Mock()
        engine = unittest.mock.Mock()
        engine.pending_count.return_value = 0
        engine.close = unittest.mock.Mock()
        engine.synchronize.return_value = {"sent": 1, "received": 1}

        with (
            patch.object(sync_service, "_client", client),
            patch.object(sync_service, "_engine", engine),
            patch.object(sync_service, "_auto_thread", None),
        ):
            result = sync_service.shutdown_sync(timeout=1)

        self.assertTrue(result)
        engine.synchronize.assert_called_once()
        engine.close.assert_called_once()
        client.close.assert_called_once()

    def test_shutdown_preserves_pending_queue_when_offline(self):
        client = unittest.mock.Mock()
        client.is_connected.return_value = True
        client.internet_available.return_value = False
        client.close = unittest.mock.Mock()
        engine = unittest.mock.Mock()
        engine.pending_count.return_value = 3
        engine.close = unittest.mock.Mock()

        with (
            patch.object(sync_service, "_client", client),
            patch.object(sync_service, "_engine", engine),
            patch.object(sync_service, "_auto_thread", None),
        ):
            result = sync_service.shutdown_sync(timeout=1)

        self.assertFalse(result)
        engine.synchronize.assert_not_called()
        engine.flush.assert_not_called()
        engine.close.assert_called_once()
        client.close.assert_called_once()

    def test_critical_shutdown_uses_flush_without_full_pull(self):
        client = unittest.mock.Mock()
        client.is_connected.return_value = True
        client.internet_available.return_value = True
        client.close = unittest.mock.Mock()
        engine = unittest.mock.Mock()
        engine.pending_count.side_effect = [2, 0]
        engine.flush.return_value = 2
        engine.close = unittest.mock.Mock()

        with (
            patch.object(sync_service, "_client", client),
            patch.object(sync_service, "_engine", engine),
            patch.object(sync_service, "_auto_thread", None),
        ):
            result = sync_service.shutdown_sync(timeout=1, full_sync=False)

        self.assertTrue(result)
        engine.flush.assert_called_once()
        engine.synchronize.assert_not_called()


class SyncEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = SyncEngine(
            supabase=None,
            database=Path(self.temp.name) / "sync.sqlite3",
            device_id="test-device",
        )

    def tearDown(self):
        self.engine.close()
        self.temp.cleanup()

    def test_offline_queue_is_idempotent(self):
        record = {"id": "a", "value": "one", "updated_at": "2026-01-01T00:00:00Z"}
        self.engine.enqueue_upsert("betty_memory", "a", record)
        self.engine.enqueue_upsert("betty_memory", "a", record)
        self.assertEqual(1, self.engine.pending_count())

    def test_delete_is_queued_as_tombstone(self):
        self.engine.enqueue_delete("betty_memory", "a")
        with self.engine._lock:
            row = self.engine._connection.execute(
                "select operation, payload from sync_queue"
            ).fetchone()
        self.assertEqual("delete", row["operation"])
        payload = json.loads(row["payload"])
        self.assertIsInstance(payload["deleted_at"], str)

    def test_status_reports_device_and_pending_operations(self):
        self.engine.enqueue_upsert(
            "betty_memory",
            "key",
            {"id": "key", "value": "value"},
        )
        status = self.engine.status()
        self.assertEqual("test-device", status["device_id"])
        self.assertEqual(1, status["pending"])


class AgendaUuidMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.agenda_path = Path(self.temp.name) / "agenda.json"
        self.original = AGENDA_FILE

    def tearDown(self):
        import betty.skills.agenda as agenda
        agenda.AGENDA_FILE = self.original
        self.temp.cleanup()

    def test_legacy_integer_reminder_is_migrated_to_uuid(self):
        import betty.skills.agenda as agenda
        agenda.AGENDA_FILE = self.agenda_path
        self.agenda_path.write_text(
            json.dumps([
                {
                    "id": 1,
                    "title": "Pagar conta",
                    "due_at": "2030-01-30T14:00",
                    "recurrence": "once",
                    "status": "pending",
                    "notified_at": None,
                }
            ]),
            encoding="utf-8",
        )
        reminders = agenda.list_pending_reminders()
        self.assertEqual(1, reminders[0]["legacy_id"])
        self.assertIsInstance(reminders[0]["uuid"], str)
        self.assertEqual(36, len(reminders[0]["uuid"]))
