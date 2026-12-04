import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from betty.skills.application_index import (
    ApplicationIndex,
    application_from_path,
    discover_application_by_name,
    _linux_desktop_applications,
    _windows_program_files_applications,
    _windows_store_applications,
    create_application,
    normalize_name,
)


class ApplicationIndexTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "applications.sqlite3"
        self.index = ApplicationIndex(self.database_path, platform="windows")

    def tearDown(self):
        self.index.stop()
        self.temporary_directory.cleanup()

    def make_application(self, name, executable, aliases=(), metadata=None):
        path = Path(self.temporary_directory.name) / executable
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        return create_application(
            name=name,
            aliases=list(aliases),
            command=(str(path),),
            launch_kind="exec",
            platform="windows",
            source="test",
            source_key=str(path),
            metadata=metadata,
        )

    def test_persistent_index_loads_into_cache(self):
        application = self.make_application("Café Editor", "editor.exe", ("Editor",))
        self.index.reconcile([application], scan_complete=True)

        reopened = ApplicationIndex(self.database_path, platform="windows")
        try:
            with patch(
                "betty.skills.application_index.sqlite3.connect",
                side_effect=AssertionError("search should use the in-memory cache"),
            ):
                matches = reopened.search("cafe editor")
            self.assertEqual([application.app_id], [match.app_id for match in matches])
            self.assertEqual("cafeeditor", normalize_name("Café Editor"))
            self.assertEqual("猫", normalize_name("猫"))
        finally:
            reopened.stop()

    def test_reconcile_only_changes_changed_records_and_removes_stale_apps(self):
        first = self.make_application("Editor", "editor.exe")
        second = self.make_application("Player", "player.exe")
        self.index.reconcile([first, second], scan_complete=True)

        updated_second = self.make_application(
            "Music Player", "player.exe", metadata={"changed": True}
        )
        changed, removed = self.index.reconcile(
            [first, updated_second],
            scan_complete=False,
        )
        self.assertEqual((1, 0), (changed, removed))
        self.assertEqual("Music Player", self.index.search("music player")[0].name)

        changed, removed = self.index.reconcile([first], scan_complete=True)
        self.assertEqual((0, 1), (changed, removed))
        self.assertEqual([], self.index.search("music player"))

    def test_search_reports_multiple_exact_matches(self):
        first = self.make_application("Chat", "one/chat.exe")
        second = self.make_application("Chat", "two/chat.exe")
        self.index.reconcile([first, second], scan_complete=True)

        self.assertEqual(2, len(self.index.search("chat")))

    def test_fuzzy_search_returns_a_close_single_match(self):
        application = self.make_application("Firefox", "firefox.exe")
        self.index.reconcile([application], scan_complete=True)

        self.assertEqual("Firefox", self.index.search("firefo")[0].name)

    def test_targeted_discovery_is_persisted_without_a_full_reconcile(self):
        application = self.make_application("New App", "new-app.exe")
        with patch(
            "betty.skills.application_index.discover_application_by_name",
            return_value=[application],
        ):
            matches = self.index.discover_targeted("New App")

        self.assertEqual([application.app_id], [match.app_id for match in matches])
        reopened = ApplicationIndex(self.database_path, platform="windows")
        try:
            self.assertEqual("New App", reopened.search("new app")[0].name)
        finally:
            reopened.stop()

    def test_linux_desktop_discovery_respects_display_name_and_visibility(self):
        applications_directory = Path(self.temporary_directory.name) / "applications"
        applications_directory.mkdir()
        (applications_directory / "org.example.editor.desktop").write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Café Editor\n"
            "Exec=/usr/bin/editor --new-window %U\n",
            encoding="utf-8",
        )
        (applications_directory / "org.example.hidden.desktop").write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Hidden Editor\n"
            "Exec=/usr/bin/hidden-editor\n"
            "NoDisplay=true\n",
            encoding="utf-8",
        )

        with patch(
            "betty.skills.application_index._linux_desktop_directories",
            return_value=[applications_directory],
        ):
            applications, complete = _linux_desktop_applications(
                "linux", "cafe editor"
            )

        self.assertTrue(complete)
        self.assertEqual(["Café Editor"], [app.name for app in applications])
        self.assertEqual(
            ("/usr/bin/editor", "--new-window"),
            applications[0].command,
        )

    def test_windows_program_files_discovery_is_targeted(self):
        root = Path(self.temporary_directory.name) / "Program Files"
        app_directory = root / "Sample Utility"
        app_directory.mkdir(parents=True)
        (app_directory / "sample.exe").touch()
        unrelated = root / "Other App"
        unrelated.mkdir()
        (unrelated / "other.exe").touch()

        with patch(
            "betty.skills.application_index._windows_application_roots",
            return_value=[root],
        ):
            applications, complete = _windows_program_files_applications(
                "windows", "sample utility"
            )

        self.assertTrue(complete)
        self.assertEqual(["Sample Utility"], [app.name for app in applications])

    def test_targeted_windows_discovery_stops_at_an_exact_installed_app(self):
        application = self.make_application("Sample App", "sample.exe", ("sample",))
        with (
            patch(
                "betty.skills.application_index._path_applications",
                return_value=([], True),
            ),
            patch(
                "betty.skills.application_index._windows_program_files_applications",
                return_value=([application], True),
            ),
            patch(
                "betty.skills.application_index._windows_registry_applications",
                side_effect=AssertionError("a later source should not be scanned"),
            ),
        ):
            matches = discover_application_by_name("sample", "windows")

        self.assertEqual([application.app_id], [match.app_id for match in matches])

    def test_windows_store_output_uses_tolerant_decoding(self):
        result = type("Result", (), {"stdout": "[]"})()
        with (
            patch(
                "betty.skills.application_index.shutil.which",
                return_value=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            ),
            patch(
                "betty.skills.application_index.subprocess.run",
                return_value=result,
            ) as run,
        ):
            applications, complete = _windows_store_applications("windows")

        self.assertTrue(complete)
        self.assertEqual([], applications)
        kwargs = run.call_args.kwargs
        self.assertEqual("replace", kwargs["errors"])

    def test_windows_executable_event_can_be_indexed_directly(self):
        folder = Path(self.temporary_directory.name) / "Installed App"
        folder.mkdir()
        executable = folder / "installed.exe"
        executable.touch()

        application = application_from_path(executable, "windows")

        self.assertIsNotNone(application)
        self.assertEqual("Installed App", application.name)
        self.assertEqual(str(executable), application.command[0])

    def test_native_filesystem_event_adds_only_the_changed_application(self):
        watched_directory = Path(self.temporary_directory.name)
        self.index._last_scan = time.time()
        with (
            patch(
                "betty.skills.application_index._watch_directories",
                return_value=[(watched_directory, False)],
            ),
            patch(
                "betty.skills.application_index._path_directories",
                return_value=[watched_directory],
            ),
        ):
            self.index.start_background_refresh()
            try:
                executable = watched_directory / "new-app.exe"
                executable.touch()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and not self.index.search("new app"):
                    time.sleep(0.05)
                self.assertEqual("new-app", self.index.search("new app")[0].name)
            finally:
                self.index.stop()


if __name__ == "__main__":
    unittest.main()
