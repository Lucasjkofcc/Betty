import unittest
from unittest.mock import Mock

from betty.ollama_shutdown import (
    is_local_configured_host,
    register_managed_process,
    shutdown_managed_ollama,
)
import betty.ollama_shutdown as ollama_shutdown


class OllamaShutdownTests(unittest.TestCase):
    def setUp(self):
        with ollama_shutdown._lock:
            ollama_shutdown._managed_processes.clear()

    def tearDown(self):
        with ollama_shutdown._lock:
            ollama_shutdown._managed_processes.clear()

    def test_remote_host_is_never_managed(self):
        with unittest.mock.patch.dict(
            "os.environ",
            {"BETTY_OLLAMA_HOST": "http://ollama.example.com:11434"},
            clear=True,
        ):
            self.assertFalse(is_local_configured_host())
            self.assertTrue(shutdown_managed_ollama())

    def test_managed_process_is_terminated_gracefully(self):
        process = Mock()
        process.poll.side_effect = [None, None]
        process.wait.return_value = 0
        register_managed_process(process)
        with unittest.mock.patch.dict(
            "os.environ",
            {"BETTY_OLLAMA_HOST": "http://127.0.0.1:11434"},
            clear=True,
        ):
            self.assertTrue(shutdown_managed_ollama(timeout=1))
        process.terminate.assert_called_once()
        process.wait.assert_called_once()
        process.kill.assert_not_called()

