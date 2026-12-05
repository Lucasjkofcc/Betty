import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AndroidLauncherTests(unittest.TestCase):
    def test_termux_script_selects_android_entry_point_from_project_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_uv = Path(temp_dir) / "uv"
            fake_uv.write_text(
                "#!/bin/sh\nprintf '%s|%s\\n' \"$PWD\" \"$*\"\n",
                encoding="utf-8",
            )
            fake_uv.chmod(0o755)
            environment = {
                "PATH": f"{temp_dir}{os.pathsep}{os.defpath}",
                "TERMUX_VERSION": "test",
            }
            result = subprocess.run(
                [str(ROOT / "run_android.sh")],
                cwd=temp_dir,
                env=environment,
                capture_output=True,
                text=True,
                check=True,
            )

        self.assertIn(str(ROOT), result.stdout)
        self.assertIn("run --no-sync python -m betty.main", result.stdout)


if __name__ == "__main__":
    unittest.main()
