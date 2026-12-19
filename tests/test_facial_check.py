import threading
import time
import unittest
from importlib import import_module
from unittest.mock import patch

import numpy as np

facial_check = import_module("betty.skills.facial_check")


class StopWorker(Exception):
    pass


class FakeCamera:
    def __init__(self):
        self.read_started = threading.Event()
        self.allow_read = threading.Event()
        self.released = threading.Event()

    def isOpened(self):
        return True

    def set(self, *_args):
        return True

    def read(self):
        self.read_started.set()
        self.allow_read.wait(timeout=2)
        return True, np.zeros((240, 320, 3), dtype=np.uint8)

    def release(self):
        self.released.set()


class FakeDetector:
    def __init__(self):
        self.detect_calls = 0

    def detect(self, _frame):
        self.detect_calls += 1
        return None, None


class FacialCheckTests(unittest.TestCase):
    def setUp(self):
        facial_check.set_facial_check_enabled(True)

    def tearDown(self):
        facial_check.set_facial_check_enabled(True)

    def _start_worker(self, errors):
        def run():
            try:
                facial_check.facial_check()
            except StopWorker:
                return
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        return worker

    def test_disabled_feature_does_not_initialize_opencv_or_camera(self):
        facial_check.set_facial_check_enabled(False)
        errors = []

        with (
            patch.object(
                facial_check.cv2.FaceDetectorYN,
                "create",
                side_effect=StopWorker,
            ) as create_detector,
            patch.object(facial_check.cv2, "VideoCapture") as open_camera,
        ):
            self.assertFalse(facial_check.has_camera())
            worker = self._start_worker(errors)
            time.sleep(0.05)

            create_detector.assert_not_called()
            open_camera.assert_not_called()

            facial_check.set_facial_check_enabled(True)
            worker.join(timeout=2)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])

    def test_disabling_waits_for_camera_release_and_stops_frame_detection(self):
        camera = FakeCamera()
        detector = FakeDetector()
        errors = []

        with (
            patch.object(
                facial_check.cv2.FaceDetectorYN,
                "create",
                side_effect=[detector, StopWorker],
            ) as create_detector,
            patch.object(facial_check.cv2, "VideoCapture", return_value=camera),
        ):
            worker = self._start_worker(errors)
            self.assertTrue(camera.read_started.wait(timeout=2))

            disabled = threading.Event()
            disabler = threading.Thread(
                target=lambda: (
                    facial_check.set_facial_check_enabled(False),
                    disabled.set(),
                )
            )
            disabler.start()
            time.sleep(0.05)
            self.assertFalse(disabled.is_set())

            camera.allow_read.set()
            self.assertTrue(disabled.wait(timeout=2))
            disabler.join(timeout=2)
            self.assertTrue(camera.released.is_set())

            calls_when_disabled = create_detector.call_count
            time.sleep(0.05)
            self.assertEqual(create_detector.call_count, calls_when_disabled)
            self.assertEqual(detector.detect_calls, 0)

            facial_check.set_facial_check_enabled(True)
            worker.join(timeout=2)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])


class FacialEconomyTests(unittest.TestCase):
    def test_opencv_runs_single_threaded_by_default(self):
        threads = facial_check.cv2.getNumThreads()
        if not isinstance(threads, int):
            self.skipTest("OpenCV simulado")
        self.assertEqual(threads, 1)

    def test_locked_screen_slows_detection(self):
        with patch("betty.features.interval", return_value=0.2):
            self.assertEqual(facial_check._intervalo_atual(False), 0.2)
            self.assertEqual(facial_check._intervalo_atual(True), facial_check.INTERVALO_BLOQUEADO)

    def test_profile_interval_is_used(self):
        with patch("betty.features.interval", return_value=0.5):
            self.assertEqual(facial_check._intervalo_atual(False), 0.5)

    def test_recent_keyboard_activity_means_user_present(self):
        from betty.skills import input_activity

        reader = input_activity.InputActivityReader()
        reader._last_activity = time.time()
        with patch.object(input_activity, "get_reader", return_value=reader), \
                patch.object(reader, "is_running", return_value=True):
            self.assertTrue(facial_check._usuario_digitando())
            reader._last_activity = time.time() - 10
            self.assertFalse(facial_check._usuario_digitando())
        with patch.object(input_activity, "get_reader", return_value=reader), \
                patch.object(reader, "is_running", return_value=False):
            self.assertFalse(facial_check._usuario_digitando())


if __name__ == "__main__":
    unittest.main()
