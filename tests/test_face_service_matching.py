import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from services import face_service as root_face_service
from esp32_speaker_app.services_new import face_service as pi_face_service


class FaceServiceMatchingTests(unittest.TestCase):
    def test_simulation_threshold_override_does_not_change_default_vision_threshold(self):
        face_record = {"name": "Registered"}
        recognizer = Mock()
        recognizer.predict.return_value = (0, 82.0)

        for service in (root_face_service, pi_face_service):
            with self.subTest(service=service.__name__), \
                    patch.object(service, "_ensure_trained"), \
                    patch.object(service, "_recognizer", recognizer), \
                    patch.object(service, "_label_to_face", {0: face_record}):
                self.assertIsNone(service.match("crop"))
                result = service.match("crop", confidence_threshold=90.0)

            self.assertEqual(result, {"face": face_record, "distance": 82.0})

    def test_pi_model_retrains_when_registration_samples_change_on_disk(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            faces_path = data_dir / "faces.json"
            faces_path.write_text("[]", encoding="utf-8")
            samples_dir = data_dir / "face_samples"
            person_dir = samples_dir / "test-face-id"
            person_dir.mkdir(parents=True)
            (person_dir / "00.png").write_bytes(b"sample")

            record = {"id": "test-face-id", "name": "Registered"}
            database = Mock()
            database.all.return_value = [record]
            training_data = (
                [np.zeros((2, 2), dtype=np.uint8)],
                [0],
                {0: record},
            )
            recognizers = [Mock(), Mock()]
            create_recognizer = Mock(side_effect=recognizers)
            fake_cv2_face = SimpleNamespace(
                LBPHFaceRecognizer_create=create_recognizer
            )

            with patch.object(pi_face_service, "FACES_DB_PATH", str(faces_path)), \
                    patch.object(pi_face_service, "SAMPLES_DIR", str(samples_dir)), \
                    patch.object(pi_face_service, "_get_db", return_value=database), \
                    patch.object(
                        pi_face_service, "_load_training_data", return_value=training_data
                    ) as load_training_data, \
                    patch.object(pi_face_service.cv2, "face", fake_cv2_face, create=True), \
                    patch.object(pi_face_service, "_trained", False), \
                    patch.object(pi_face_service, "_recognizer", None), \
                    patch.object(pi_face_service, "_label_to_face", {}), \
                    patch.object(pi_face_service, "_training_signature", None), \
                    patch.object(pi_face_service, "_last_training_check", 0.0):
                pi_face_service._ensure_trained()
                (person_dir / "01.png").write_bytes(b"new-sample")
                pi_face_service._last_training_check = time.monotonic() - 2.0
                pi_face_service._ensure_trained()

            self.assertEqual(create_recognizer.call_count, 2)
            self.assertEqual(load_training_data.call_count, 2)


if __name__ == "__main__":
    unittest.main()
