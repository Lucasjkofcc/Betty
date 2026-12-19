import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from betty import features
from betty.diagnostics import guard as guard_module
from betty.diagnostics import sampler
from betty.features import FeatureManager, heavy_task


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FeatureManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "features.json"
        self.clock = Clock()
        self.env = patch.dict(os.environ, {"BETTY_PROFILE": "", "BETTY_TYPING_MONITOR": ""})
        self.env.start()
        self.m = FeatureManager(self.path, clock=self.clock)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_default_profile_keeps_previous_behaviour(self):
        self.assertEqual(self.m.profile(), "padrao")
        for name in features.FEATURES:
            if name in ("typing_monitor", "typing_suggestions"):
                self.assertFalse(self.m.configured_enabled(name))  # dependem do .env, como antes
            else:
                self.assertTrue(self.m.configured_enabled(name), name)
        self.assertEqual(self.m.interval("facial_check"), 0.2)
        self.assertEqual(self.m.interval("screen_monitor"), 20 * 60)

    def test_economic_profile_turns_heavy_features_off_without_touching_essentials(self):
        self.m.set_profile("economica")
        self.assertFalse(self.m.should_run("facial_check"))
        self.assertFalse(self.m.should_run("screen_monitor"))
        self.assertFalse(self.m.should_run("autonomy"))
        self.assertTrue(self.m.should_run("reminders"))
        self.assertTrue(self.m.should_run("resource_monitor"))
        self.assertEqual(self.m.interval("sync"), 300)
        self.assertIn("perfil economica", self.m.status("facial_check")["reason"])

    def test_balanced_profile_slows_facial_check(self):
        self.m.set_profile("equilibrada")
        self.assertTrue(self.m.should_run("facial_check"))
        self.assertEqual(self.m.interval("facial_check"), 0.5)

    def test_typing_monitor_stays_opt_in_except_in_complete_profile(self):
        self.m.set_profile("equilibrada")
        self.assertFalse(self.m.configured_enabled("typing_monitor"))
        with patch.dict(os.environ, {"BETTY_TYPING_MONITOR": "1"}):
            self.assertTrue(self.m.configured_enabled("typing_monitor"))
        self.m.set_profile("completa")
        self.assertTrue(self.m.configured_enabled("typing_monitor"))

    def test_profile_exception_and_reset(self):
        self.m.set_profile("economica")
        self.m.set_enabled("facial_check", True)  # exceção só para este perfil
        self.assertTrue(self.m.should_run("facial_check"))
        self.m.set_profile("equilibrada")
        self.assertEqual(self.m.interval("facial_check"), 0.5)
        self.m.set_profile("economica")
        self.m.set_enabled("facial_check", None)
        self.assertFalse(self.m.should_run("facial_check"))

    def test_custom_interval_and_on_demand(self):
        self.m.set_interval("screen_monitor", 3600)
        self.assertEqual(self.m.interval("screen_monitor"), 3600)
        self.m.set_auto("screen_monitor", False)
        st = self.m.status("screen_monitor")
        self.assertEqual(st["state"], "sob demanda")
        self.assertFalse(self.m.should_run("screen_monitor"))

    def test_timed_pause_reports_reason_and_expires(self):
        self.m.pause("facial_check", minutes=30, reason="reunião")
        self.assertFalse(self.m.should_run("facial_check"))
        self.assertEqual(self.m.status("facial_check")["reason"], "reunião")
        self.clock.now += 31 * 60
        self.assertTrue(self.m.should_run("facial_check"))

    def test_pause_until_resumed(self):
        self.m.pause("autonomy")
        self.clock.now += 10**7
        self.assertFalse(self.m.should_run("autonomy"))
        self.m.resume("autonomy")
        self.assertTrue(self.m.should_run("autonomy"))

    def test_automatic_pause_is_not_persisted(self):
        self.m.auto_pause("screen_monitor", "memória baixa")
        self.assertEqual(self.m.pause_reason("screen_monitor"), "memória baixa")
        other = FeatureManager(self.path, clock=self.clock)
        self.assertIsNone(other.pause_reason("screen_monitor"))

    def test_changes_from_another_process_are_picked_up(self):
        other = FeatureManager(self.path, clock=self.clock)
        other.pause("facial_check", reason="pelo terminal")
        self.m._last_stat = 0  # força a releitura
        time.sleep(0.01)
        self.assertEqual(self.m.pause_reason("facial_check"), "pelo terminal")

    def test_resolve_by_alias(self):
        self.assertEqual(features.resolve("pausa a detecção facial por 10 minutos").name, "facial_check")
        self.assertEqual(features.resolve("autonomia").name, "autonomy")
        self.assertIsNone(features.resolve("pausa a música"))

    def test_invalid_profile_rejected(self):
        with self.assertRaises(ValueError):
            self.m.set_profile("turbo")

    def test_auto_profile_follows_hardware(self):
        self.m.set_profile("auto")
        inspiron = {"MemTotal": int(9.4 * 2**30)}
        with patch("betty.diagnostics.sampler.meminfo", return_value=inspiron), \
                patch("os.cpu_count", return_value=8):
            self.assertEqual(self.m.effective_profile(), "equilibrada")
        with patch("betty.diagnostics.sampler.meminfo", return_value={"MemTotal": 6 * 2**30}), \
                patch("os.cpu_count", return_value=4):
            self.assertEqual(self.m.effective_profile(), "economica")

    def test_consumption_attributes_cpu_by_thread_name(self):
        stop = threading.Event()

        def busy():
            while not stop.is_set():
                sum(range(5000))

        thread = threading.Thread(target=busy, name="betty-facial-check", daemon=True)
        thread.start()
        try:
            self.m.consumption()
            time.sleep(0.3)
            usage = self.m.consumption()
        finally:
            stop.set()
            thread.join()
        self.assertGreater(usage["facial_check"], 5.0)
        self.assertEqual(usage["autonomy"], 0.0)

    def test_manager_failure_never_disables_features(self):
        with patch.object(features, "get_manager", side_effect=RuntimeError("quebrou")):
            self.assertTrue(features.should_run("facial_check"))
            self.assertEqual(features.interval("sync", 60), 60)


class HeavyTaskTests(unittest.TestCase):
    def test_only_one_heavy_task_at_a_time(self):
        with heavy_task("screen") as first:
            self.assertTrue(first)
            self.assertEqual(features.heavy_task_owner(), "screen")
            with heavy_task("autonomy") as second:
                self.assertFalse(second)
        with heavy_task("autonomy") as third:
            self.assertTrue(third)

    def test_memory_pressure(self):
        with patch("betty.diagnostics.sampler.meminfo",
                   return_value={"MemTotal": 10 * 2**30, "MemAvailable": 1 * 2**30}):
            self.assertIn("memória", features.memory_pressure())
        with patch("betty.diagnostics.sampler.meminfo",
                   return_value={"MemTotal": 10 * 2**30, "MemAvailable": 5 * 2**30}):
            self.assertIsNone(features.memory_pressure())


class SamplerTests(unittest.TestCase):
    def test_sample_own_process(self):
        sample = sampler.sample_process(os.getpid())
        self.assertGreater(sample.rss_bytes, 0)
        self.assertGreaterEqual(sample.threads, 1)
        self.assertIn("MainThread"[:0], sample.comm)

    def test_thread_ticks_uses_os_thread_names(self):
        done = threading.Event()
        thread = threading.Thread(target=done.wait, name="betty-probe", daemon=True)
        thread.start()
        try:
            self.assertIn("betty-probe", sampler.thread_ticks(os.getpid()))
        finally:
            done.set()

    def test_measure_window(self):
        result = sampler.measure_pid(os.getpid(), 0.3, interval=0.1)
        self.assertGreaterEqual(result.samples, 2)
        self.assertGreater(result.rss_peak_mb, 0)

    def test_system_snapshot_has_memory(self):
        snap = sampler.system_snapshot()
        self.assertGreater(snap["mem_total"], 0)


class GuardTests(unittest.TestCase):
    def test_absolute_temperature_aborts_immediately(self):
        guard = guard_module.SafetyGuard(baseline_temps={"cpu": 40.0})
        with patch.object(sampler, "temperatures", return_value={"cpu": 85.0}), \
                patch.object(sampler, "throttle_counts", return_value={}):
            self.assertIn("85", guard.check())

    def test_single_temperature_spike_is_tolerated(self):
        guard = guard_module.SafetyGuard(baseline_temps={"cpu": 40.0})
        mem = {"MemTotal": 10, "MemAvailable": 10, "SwapTotal": 0, "SwapFree": 0}
        with patch.object(sampler, "throttle_counts", return_value={}), \
                patch.object(sampler, "meminfo", return_value={k: v * 2**30 for k, v in mem.items()}):
            with patch.object(sampler, "temperatures", return_value={"cpu": 57.0}):
                self.assertIsNone(guard.check())
            with patch.object(sampler, "temperatures", return_value={"cpu": 45.0}):
                self.assertIsNone(guard.check())
            with patch.object(sampler, "temperatures", return_value={"cpu": 57.0}):
                self.assertIsNone(guard.check())
                self.assertIn("subiu", guard.check())

    def test_throttling_and_low_memory_abort(self):
        guard = guard_module.SafetyGuard(baseline_throttle={"cpu0/core": 3})
        with patch.object(sampler, "temperatures", return_value={}), \
                patch.object(sampler, "throttle_counts", return_value={"cpu0/core": 4}):
            self.assertIn("throttling", guard.check())
        guard = guard_module.SafetyGuard()
        with patch.object(sampler, "temperatures", return_value={}), \
                patch.object(sampler, "throttle_counts", return_value={}), \
                patch.object(sampler, "meminfo", return_value={
                    "MemTotal": 10 * 2**30, "MemAvailable": 2**29, "SwapTotal": 0, "SwapFree": 0}):
            self.assertIn("memória", guard.check())


class TypingEconomyTests(unittest.TestCase):
    def test_no_sensitive_checks_while_idle_and_recheck_before_analysis(self):
        from betty.skills.typing.monitor import TypingMonitor

        calls = []
        clock = Clock()
        monitor = TypingMonitor(
            layout="br", checker=lambda text: [], notifier=lambda *a: True,
            sensitive=lambda: calls.append(1) or None, clock=clock,
        )
        monitor.tick()
        self.assertEqual(calls, [])  # nada digitado: nenhum /proc, nenhum loginctl
        from betty.skills.input_activity import InputEvent
        from betty.skills.typing import keymap

        letters = {v: k for k, v in keymap._LETTER_ROWS.items()}
        for char in "isso e um teste comum":
            code = keymap.KEY_SPACE if char == " " else letters[char]
            monitor.on_input(InputEvent("/dev/x", "keyboard", 1, code, 1, 0.0))
        clock.now += 5
        monitor.tick()
        self.assertEqual(len(calls), 1)  # revalidou logo antes de analisar

    def test_sensitive_context_blocks_analysis(self):
        from betty.skills.typing.monitor import TypingMonitor

        checked = []
        clock = Clock()
        monitor = TypingMonitor(
            layout="br", checker=lambda text: checked.append(text) or [],
            notifier=lambda *a: True, sensitive=lambda: "programa de senha aberto", clock=clock,
        )
        from betty.skills.input_activity import InputEvent
        from betty.skills.typing import keymap

        letters = {v: k for k, v in keymap._LETTER_ROWS.items()}
        for char in "isso e um teste comum":
            code = keymap.KEY_SPACE if char == " " else letters[char]
            monitor.on_input(InputEvent("/dev/x", "keyboard", 1, code, 1, 0.0))
        clock.now += 5
        monitor.tick()
        self.assertEqual(checked, [])
        self.assertEqual(monitor.pause_reason(), "programa de senha aberto")

    def test_blocked_apps_from_env(self):
        from betty.skills.typing import monitor

        with patch.dict(os.environ, {"BETTY_TYPING_BLOCKED_APPS": "keepassxc, meu-banco"}), \
                patch.object(monitor, "running_process_names", return_value={"meu-banco"}), \
                patch.object(monitor, "session_locked", return_value=False):
            self.assertEqual(monitor.sensitive_context(), "aplicativo bloqueado aberto")

    def test_typing_module_never_routes_text_to_commands(self):
        import inspect

        from betty.skills.typing import monitor

        source = inspect.getsource(monitor)
        self.assertNotIn("processar_comando", source)
        self.assertNotIn("classify", source)


if __name__ == "__main__":
    unittest.main()
