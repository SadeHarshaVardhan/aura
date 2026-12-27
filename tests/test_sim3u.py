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


if __name__ == "__main__":
    unittest.main()
