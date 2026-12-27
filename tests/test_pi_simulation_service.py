import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def load_pi_simulation_service():
    cv2_stub = types.ModuleType("cv2")
    cv2_stub.INTER_CUBIC = 2
    cv2_stub.resize = Mock(return_value="enlarged-person-crop")
    numpy_stub = types.ModuleType("numpy")
    numpy_stub.int32 = "int32"
    numpy_stub.array = lambda values, dtype=None: values

    service_path = (
        Path(__file__).resolve().parents[1]
        / "esp32_speaker_app"
        / "services_new"
        / "simulation_service.py"
    )
    spec = importlib.util.spec_from_file_location("pi_simulation_service_test", service_path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"cv2": cv2_stub, "numpy": numpy_stub}):
        spec.loader.exec_module(module)
    return module


class PiSimulationFaceRecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = load_pi_simulation_service()

    def setUp(self):
        self.service.cv2.resize.reset_mock()
        self.service.cv2.resize.return_value = "enlarged-person-crop"

    def test_small_person_crop_is_enlarged_before_face_match(self):
        person_crop = Mock()
        person_crop.shape = (100, 80, 3)

        class Frame:
            shape = (480, 640, 3)

            def __getitem__(self, region):
                self.region = region
                return person_crop

        frame = Frame()
        face_service = Mock()
        face_service.detect_face.return_value = ((10, 10, 20, 20), "face-crop")
        face_service.match.return_value = {"face": {"name": "Harsha"}}

        with patch.object(self.service, "_get_face_service", return_value=face_service):
            name = self.service._recognize_person(frame, -5, 10, 100, 140)

        self.assertEqual(name, "Harsha")
        self.assertEqual(frame.region, (slice(10, 140), slice(0, 100)))
        self.service.cv2.resize.assert_called_once_with(
            person_crop, (320, 400), interpolation=self.service.cv2.INTER_CUBIC
        )
        face_service.detect_face.assert_called_once_with("enlarged-person-crop")
        face_service.match.assert_called_once_with(
            "face-crop",
            confidence_threshold=self.service.FACE_CONFIDENCE_THRESHOLD,
        )

    def test_detected_but_unmatched_face_is_labeled_unknown(self):
        face_service = Mock()
        face_service.detect_face.return_value = ((1, 2, 3, 4), "face-crop")
        face_service.match.return_value = None

        class Frame:
            shape = (480, 640, 3)

            def __getitem__(self, region):
                return Mock(shape=(120, 400, 3))

        with patch.object(self.service, "_get_face_service", return_value=face_service):
            name = self.service._recognize_person(Frame(), 10, 10, 410, 130)

        self.assertEqual(name, "Unknown")
        self.service.cv2.resize.assert_not_called()

    def test_registered_face_detection_uses_face_service_weights(self):
        face_service = Mock()
        face_service.detect_face.return_value = ((10, 20, 40, 50), "normalized-crop")
        face_service.match.return_value = {"face": {"name": "Harsha"}}

        with patch.object(self.service, "_get_face_service", return_value=face_service):
            box, result, status = self.service._detect_registered_face("camera-frame")

        self.assertEqual(box, (10, 20, 40, 50))
        self.assertEqual(result["face"]["name"], "Harsha")
        self.assertEqual(status, "FACE: Harsha")
        face_service.detect_face.assert_called_once_with("camera-frame")
        face_service.match.assert_called_once_with(
            "normalized-crop",
            confidence_threshold=self.service.FACE_CONFIDENCE_THRESHOLD,
        )

    def test_service_owns_its_model_path_and_geometry_instead_of_importing_sim3u(self):
        project_root = Path(__file__).resolve().parents[1] / "esp32_speaker_app"

        self.assertEqual(self.service.MODEL_FILE, str(project_root / "yolov8n.pt"))
        self.assertNotIn("sim3u", self.service.__dict__)

    def test_pi_service_uses_prototype_geometry_with_pi_sized_dashboard(self):
        self.assertEqual(self.service.CAMERA_HEIGHT_M, 0.35)
        self.assertEqual(self.service.CAMERA_PITCH_DEG, 12.0)
        self.assertEqual(self.service.HFOV_DEG, 70.0)
        self.assertEqual(self.service.RED_DISTANCE_M, 0.6)
        self.assertEqual(self.service.YELLOW_DISTANCE_M, 1.2)
        self.assertEqual(self.service.MAX_DISTANCE_M, 3.0)
        self.assertEqual(self.service.DISTANCE_MARKERS_M, (0.5, 1.0, 1.5, 2.0, 2.5))
        self.assertEqual((self.service.DASH_W, self.service.DASH_H), (640, 360))

        polygon = self.service.make_path_polygon(1000, 600)
        self.assertEqual(polygon, [
            [40, 599],
            [390, 228],
            [610, 228],
            [960, 599],
        ])

    def test_pi_lateral_offset_is_positive_to_the_right_of_image_center(self):
        offset = self.service.estimate_lateral_offset(600, 1000, 500.0, 2.0)

        self.assertAlmostEqual(offset, 0.4)

    def test_process_frame_returns_scaled_dashboard_and_keeps_clear_status(self):
        service = self.service

        class Dashboard:
            def __setitem__(self, _region, _value):
                pass

        dashboard = Dashboard()
        camera_display = SimpleNamespace(shape=(service.CAM_H, service.CAM_W, 3))
        camera_frame = SimpleNamespace(shape=(480, 640, 3))
        camera_frame.copy = Mock(return_value=camera_frame)

        class Polygon:
            def astype(self, _dtype):
                return self

        service.cv2.INTER_AREA = 3
        service.cv2.FONT_HERSHEY_SIMPLEX = 0
        service.cv2.LINE_AA = 1
        service.cv2.putText = Mock()
        service.cv2.resize = Mock(return_value=camera_display)
        service.np.float32 = "float32"
        service.np.uint8 = "uint8"
        service.np.full = Mock(return_value=dashboard)
        service._frame_count = 0
        service._last_dets = []
        model = Mock(return_value=[SimpleNamespace(boxes=None)])

        with patch.object(service, "_get_model", return_value=model) as model_patch, \
                patch.object(
                    service, "_detect_registered_face",
                    return_value=(None, None, "FACE: NO FACE"),
                ), \
                patch.object(service, "make_path_polygon", return_value=Polygon()), \
                patch.object(service, "draw_classic_guidelines"), \
                patch.object(service, "draw_side_panel") as draw_side_panel:
            result, status = service.process_frame(camera_frame)

        model_patch.assert_called_once()
        self.assertIs(result, dashboard)
        self.assertEqual(status, "GREEN - PATH CLEAR | FACE: NO FACE")
        draw_side_panel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
