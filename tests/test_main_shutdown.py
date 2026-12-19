import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from betty import aprendizado, main, memory_store, monitoramento, tarefas
from betty.skills import autonomy


class FakeThread:
    def __init__(self, *_args, **_kwargs):
        pass

    def start(self):
        pass

    def join(self, timeout=None):
        pass


class FakeResourceMonitor:
    available = True
    error = None
    thread = None

    def __init__(self, **_kwargs):
        self.stop = Mock()
        self.record_shutdown_result = Mock()

    def start(self):
        pass


class MainShutdownTests(unittest.TestCase):
    def test_simple_relative_reminder_does_not_call_language_model(self):
        reminder = {
            "id": "test-reminder",
            "title": "tomar agua",
            "due_at": "2030-01-30T14:01",
        }
        with (
            patch.object(main, "classify", side_effect=AssertionError("LLM not needed")),
            patch.object(main, "create_reminder", return_value=reminder) as create,
            patch.object(main, "responder"),
        ):
            main._processar_comando("me lembra daqui a 1 minuto tomar agua")

        self.assertEqual("tomar agua", create.call_args.args[2])

    def test_shutdown_event_exits_linux_run_and_finishes_cleanup(self):
        shutdown_requested = threading.Event()
        shutdown_requested.set()
        monitor = FakeResourceMonitor()
        with (
            tempfile.TemporaryDirectory() as temp_dir,
            # run() abre bancos na pasta de dados: nunca a pasta real do usuário.
            patch.dict(os.environ, {"BETTY_DATA_DIR": temp_dir}),
            # e os bancos abertos não vazam para os testes seguintes
            patch.object(memory_store, "_store", None),
            patch.object(aprendizado, "_learner", None),
            patch.object(tarefas, "_engine", None),
            patch.object(monitoramento, "_history", None),
            patch.object(autonomy.memory, "MEMORY_FILE", Path(temp_dir) / "memory.json"),
            patch.object(main, "_autonomy_manager", None),
            patch.object(main, "is_android", return_value=False),
            patch.object(main, "shutdown_requested", shutdown_requested),
            patch.object(main, "initialize_application_index"),
            patch.object(main, "has_battery", return_value=False),
            patch.object(main, "stop_application_index") as stop_index,
            patch.object(main, "main", side_effect=AssertionError("loop should exit")),
            patch.object(main, "voice_listener_thread", None),
            patch.object(main.threading, "Thread", FakeThread),
            patch("betty.sync_service.get_sync", return_value=(None, None)),
            patch("betty.sync_service.enqueue_upsert"),
            patch("betty.sync_service.shutdown_sync", return_value=True) as shutdown_sync,
            patch("betty.resource_monitor.ResourceMonitor", return_value=monitor),
        ):
            main.run()

        stop_index.assert_called_once()
        shutdown_sync.assert_called_once_with(timeout=8.0, full_sync=True)
        monitor.stop.assert_called_once()
        monitor.record_shutdown_result.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main()
