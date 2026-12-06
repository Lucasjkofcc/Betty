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
            ollama_shutdown._managed_identity.clear()

    def tearDown(self):
        with ollama_shutdown._lock:
            ollama_shutdown._managed_processes.clear()
            ollama_shutdown._managed_identity.clear()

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

    def test_process_pid_reuse_is_not_terminated(self):
        process = Mock()
        process.pid = 4242
        process.poll.return_value = None
        with unittest.mock.patch(
            "betty.ollama_shutdown._process_identity",
            side_effect=[("linux-start-time", "old"), ("linux-start-time", "new")],
        ):
            register_managed_process(process)
            self.assertFalse(shutdown_managed_ollama(timeout=1))
        process.terminate.assert_not_called()
        process.kill.assert_not_called()

    def test_graceful_failure_falls_back_to_kill_only_for_same_process(self):
        process = Mock()
        process.poll.side_effect = [None, None]
        process.terminate.side_effect = OSError("graceful failed")
        process.wait.return_value = 0
        register_managed_process(process)
        self.assertFalse(shutdown_managed_ollama(timeout=1))
        process.kill.assert_called_once()

    def test_opt_in_starts_ollama_when_binary_is_found_and_server_is_down(self):
        process = Mock()
        with (
            unittest.mock.patch.dict(
                "os.environ",
                {
                    "BETTY_OLLAMA_HOST": "http://127.0.0.1:11434",
                    "BETTY_START_OLLAMA": "1",
                },
                clear=True,
            ),
            unittest.mock.patch.object(
                ollama_shutdown, "_server_reachable", return_value=False
            ),
            unittest.mock.patch.object(
                ollama_shutdown.shutil, "which", return_value="/usr/bin/ollama"
            ),
            unittest.mock.patch.object(
                ollama_shutdown.subprocess, "Popen", return_value=process
            ) as popen,
            unittest.mock.patch.object(ollama_shutdown, "_last_start_attempt", 0),
            unittest.mock.patch.object(
                ollama_shutdown.time, "monotonic", return_value=100
            ),
        ):
            self.assertTrue(ollama_shutdown.ensure_managed_ollama())

        popen.assert_called_once_with(
            ["/usr/bin/ollama", "serve"],
            stdin=ollama_shutdown.subprocess.DEVNULL,
            stdout=ollama_shutdown.subprocess.DEVNULL,
            stderr=ollama_shutdown.subprocess.DEVNULL,
            start_new_session=True,
        )
        self.assertIn(process, ollama_shutdown._managed_processes)

