import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import tomllib
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class AndroidWithoutPsutilTests(unittest.TestCase):
    def test_android_extra_does_not_depend_on_psutil(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = project["project"]["optional-dependencies"]
        self.assertNotIn("psutil", extras["android"])
        self.assertIn("psutil>=7.2.2", extras["desktop"])

    def test_android_text_startup_does_not_import_psutil(self):
        with tempfile.TemporaryDirectory() as data_dir:
            script = r'''
import builtins
real_import = builtins.__import__
def import_without_psutil(name, *args, **kwargs):
    if name in {"psutil", "ollama"} or name.startswith(("psutil.", "ollama.")):
        raise ModuleNotFoundError(f"{name} intentionally unavailable")
    return real_import(name, *args, **kwargs)
builtins.__import__ = import_without_psutil

import betty.main as main
from unittest.mock import patch
from betty import android
with (
    patch("betty.android.SupabaseClient", side_effect=android.SupabaseError("missing config")),
    patch("builtins.input", return_value="sair"),
):
    main.run()
'''
            environment = os.environ.copy()
            environment.update(
                {
                    "PREFIX": "/data/data/com.termux/files/usr",
                    "PYTHONPATH": str(ROOT / "src"),
                    "BETTY_DATA_DIR": data_dir,
                    "BETTY_SUPABASE_URL": "",
                    "BETTY_SUPABASE_ANON_KEY": "",
                    "SUPABASE_URL": "",
                    "SUPABASE_ANON_KEY": "",
                    "SUPABASE_KEY": "",
                    "SUPASE_KEY": "",
                }
            )
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=15,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Interface texto Android iniciada", result.stdout)
        self.assertIn("Encerrada", result.stdout)

    def test_procfs_metrics_work_when_psutil_is_missing(self):
        from betty.skills import system

        with patch.object(system, "psutil", None):
            self.assertGreaterEqual(system.get_uptime_seconds(), 0)
            self.assertGreaterEqual(system.ram_percent(), 0)
            self.assertLessEqual(system.ram_percent(), 100)
            self.assertGreaterEqual(system._proc_cpu_percent(interval=0), 0)
            self.assertIn("armazenamento", system.disk_info())

    def test_termux_api_battery_is_used_when_psutil_is_missing(self):
        from betty.skills import battery

        class Result:
            stdout = '{"percentage": 67, "plugged": "PLUGGED_USB"}'

        with (
            patch.object(battery, "psutil", None),
            patch("betty.skills.battery.is_android", return_value=True),
            patch("betty.skills.battery.shutil.which", return_value="/usr/bin/termux-battery-status"),
            patch("betty.skills.battery.subprocess.run", return_value=Result()),
        ):
            self.assertEqual(67, battery.get_battery())
            self.assertTrue(battery.get_plugged())

    def test_missing_termux_api_reports_battery_unavailable(self):
        from betty.skills import battery

        with (
            patch.object(battery, "psutil", None),
            patch("betty.skills.battery.is_android", return_value=True),
            patch("betty.skills.battery.shutil.which", return_value=None),
            patch("builtins.print") as print_message,
        ):
            self.assertIsNone(battery.get_battery())
        self.assertIn(
            "Bateria indisponível",
            print_message.call_args.args[0],
        )


if __name__ == "__main__":
    unittest.main()
