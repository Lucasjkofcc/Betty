import unittest
from unittest.mock import Mock, patch

from betty.resource_monitor import ResourceMonitor


class ResourceMonitorTests(unittest.TestCase):
    def normal_values(self):
        return {
            "cpu_global": 20.0,
            "ram_global": 40.0,
            "ram_available_mb": 4000.0,
            "ram_betty_percent": 10.0,
            "ram_betty_mb": 500.0,
            "cpu_betty": 5.0,
        }

    def elevated_values(self, **changes):
        values = self.normal_values()
        values.update(changes)
        return values

    def test_normal_usage_does_not_create_shutdown(self):
        monitor = ResourceMonitor(shutdown=lambda reason: self.fail(reason))
        monitor.available = True
        monitor.evaluate(self.normal_values())
        self.assertEqual({}, monitor._active_incidents)

    def test_short_cpu_elevation_does_not_shutdown(self):
        calls = []
        monitor = ResourceMonitor(shutdown=lambda reason: calls.append(reason))
        monitor.available = True
        monitor.warning_seconds = 30
        with patch("betty.resource_monitor.time.monotonic", side_effect=[0, 29]):
            monitor.evaluate(self.elevated_values(cpu_global=95.0))
            monitor.evaluate(self.elevated_values(cpu_global=95.0))
        self.assertEqual([], calls)
        self.assertIn("CPU global", monitor._active_incidents)

    def test_continuous_cpu_elevation_shutdowns_once(self):
        calls = []
        monitor = ResourceMonitor(shutdown=lambda reason: calls.append(reason))
        monitor.available = True
        monitor.warning_seconds = 30
        with patch("betty.resource_monitor.time.monotonic", side_effect=[0, 30, 31]):
            monitor.evaluate(self.elevated_values(cpu_global=95.0))
            monitor.evaluate(self.elevated_values(cpu_global=95.0))
            monitor.evaluate(self.elevated_values(cpu_global=95.0))
        self.assertEqual(1, len(calls))

    def test_multiple_critical_resources_only_request_one_shutdown(self):
        calls = []
        monitor = ResourceMonitor(shutdown=lambda reason: calls.append(reason))
        monitor.available = True
        monitor.warning_seconds = 30
        overloaded = self.elevated_values(cpu_global=95, ram_global=95)
        with patch("betty.resource_monitor.time.monotonic", side_effect=[0, 30, 31]):
            monitor.evaluate(overloaded)
            monitor.evaluate(overloaded)
            monitor.evaluate(overloaded)
        self.assertEqual(1, len(calls))

    def test_global_ram_elevation_is_detected(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.evaluate(self.elevated_values(ram_global=95.0))
        self.assertIn("RAM global", monitor._active_incidents)

    def test_betty_ram_elevation_is_detected(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.evaluate(self.elevated_values(ram_betty_percent=45.0))
        self.assertIn("RAM da Betty", monitor._active_incidents)

    def test_low_available_memory_is_detected(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.evaluate(self.elevated_values(ram_available_mb=100.0))
        self.assertIn("Memória disponível", monitor._active_incidents)

    def test_cpu_and_ram_incidents_are_independent_and_report_once(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.alert_seconds = 0
        announce = Mock()
        monitor.announce = announce
        values = self.elevated_values(cpu_global=95, ram_global=95)
        monitor.evaluate(values)
        monitor.evaluate(values)
        self.assertEqual(2, announce.call_count)
        self.assertEqual(
            {"CPU global", "RAM global"},
            set(monitor._active_incidents),
        )

    def test_hysteresis_and_recovery_cooldown_suppress_repeated_alerts(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.alert_seconds = 0
        announce = Mock()
        monitor.announce = announce
        monitor.recovery_cooldown = 60
        with patch(
            "betty.resource_monitor.time.monotonic",
            side_effect=[0, 10, 11, 20, 69, 71],
        ):
            monitor.evaluate(self.elevated_values(cpu_global=95))
            monitor.evaluate(self.elevated_values(cpu_global=88))
            monitor.evaluate(self.elevated_values(cpu_global=84))
            monitor.evaluate(self.elevated_values(cpu_global=95))
            monitor.evaluate(self.elevated_values(cpu_global=95))
            monitor.evaluate(self.elevated_values(cpu_global=95))
        self.assertEqual(2, announce.call_count)

    def test_short_resource_spike_recovers_without_alert(self):
        monitor = ResourceMonitor()
        monitor.available = True
        announce = Mock()
        monitor.announce = announce
        with patch(
            "betty.resource_monitor.time.monotonic",
            side_effect=[0, 5, 6],
        ):
            monitor.evaluate(self.elevated_values(cpu_global=95))
            monitor.evaluate(self.elevated_values(cpu_global=95))
            monitor.evaluate(self.normal_values())
        announce.assert_not_called()
        self.assertEqual({}, monitor._active_incidents)

    def test_process_cpu_is_normalized_and_excludes_monitor_thread(self):
        monitor = ResourceMonitor()
        monitor._process_cpu_sample = (10.0, 20.0, 2.0)
        measured = monitor._normalized_process_cpu(15.0, 21.0, 2.25, 4)
        self.assertAlmostEqual(3.75, measured)

    def test_protection_toggle_keeps_monitoring_and_clears_incident_state(self):
        monitor = ResourceMonitor()
        monitor.available = True
        monitor.evaluate(self.elevated_values(cpu_global=95))
        monitor.set_enabled(False)
        self.assertFalse(monitor.status()["enabled"])
        self.assertEqual({}, monitor._active_incidents)
        monitor.set_enabled(True)
        self.assertTrue(monitor.status()["enabled"])

    def test_disabled_psutil_is_reported(self):
        with patch("builtins.__import__", side_effect=ImportError("psutil")):
            monitor = ResourceMonitor()
        self.assertFalse(monitor.available)
        self.assertIn("psutil", monitor.error)


if __name__ == "__main__":
    unittest.main()
