import unittest
from unittest.mock import patch

import numpy as np

import sim3u


class Sim3uFaceRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((240, 320, 3), dtype=np.uint8)

    def test_registered_face_is_returned_as_recognized(self):
        face_record = {"face": {"name": "Harsha"}, "distance": 31.0}
        with patch.object(
            sim3u.face_service, "detect_face", return_value=((30, 40, 80, 80), "crop")
        ), patch.object(sim3u.face_service, "match", return_value=face_record):
            annotated, result, status = sim3u.annotate_face(self.frame.copy())

        self.assertEqual(status, "RECOGNIZED")
        self.assertIs(result, face_record)
        self.assertEqual(annotated.shape, self.frame.shape)

    def test_detected_but_unregistered_face_is_unknown(self):
        with patch.object(
            sim3u.face_service, "detect_face", return_value=((30, 40, 80, 80), "crop")
        ), patch.object(sim3u.face_service, "match", return_value=None):
            _, result, status = sim3u.annotate_face(self.frame.copy())

        self.assertIsNone(result)
        self.assertEqual(status, "UNKNOWN")

    def test_missing_face_does_not_attempt_matching(self):
        with patch.object(
            sim3u.face_service, "detect_face", return_value=(None, None)
        ), patch.object(sim3u.face_service, "match") as match:
            _, result, status = sim3u.annotate_face(self.frame.copy())

        self.assertIsNone(result)
        self.assertEqual(status, "NO FACE")
        match.assert_not_called()

    def test_camera_view_preserves_source_aspect_ratio_with_letterboxing(self):
        source = np.full((720, 1280, 3), 255, dtype=np.uint8)

        fitted = sim3u.fit_frame(source, 900, 720)

        self.assertEqual(fitted.shape, (720, 900, 3))
        self.assertTrue(np.all(fitted[0:100] == sim3u.BG_DARK))
        self.assertTrue(np.all(fitted[200:520] == 255))

    def test_camera_view_fills_matching_aspect_ratio_target(self):
        source = np.full((480, 640, 3), 255, dtype=np.uint8)

        fitted = sim3u.fit_frame(source, 900, 675)

        self.assertTrue(np.all(fitted == 255))


if __name__ == "__main__":
    unittest.main()
