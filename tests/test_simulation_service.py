import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def load_simulation_service():
    cv2_stub = types.ModuleType("cv2")
    numpy_stub = types.ModuleType("numpy")
    numpy_stub.int32 = "int32"
    numpy_stub.array = lambda values, dtype=None: values

    service_path = Path(__file__).resolve().parents[1] / "services" / "simulation_service.py"
    spec = importlib.util.spec_from_file_location("aura_simulation_service_test", service_path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"cv2": cv2_stub, "numpy": numpy_stub}):
        spec.loader.exec_module(module)
    return module


class SimulationServiceGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = load_simulation_service()

    def test_projected_distance_round_trips_through_estimator(self):
        image_height = 720
        focal_px = 1100.0
        pixel_y = self.service.project_distance_to_y(0.5, image_height, focal_px)

        measured_distance = self.service.estimate_ground_distance(
            pixel_y, image_height, focal_px
        )

        self.assertAlmostEqual(measured_distance, 0.5, places=2)

    def test_reference_camera_geometry_matches_standalone_prototype(self):
        self.assertEqual(self.service.CAMERA_HEIGHT_M, 0.35)
        self.assertEqual(self.service.CAMERA_PITCH_DEG, 12.0)
        self.assertEqual(self.service.HFOV_DEG, 70.0)
        self.assertEqual(self.service.RED_DISTANCE_M, 0.6)
        self.assertEqual(self.service.YELLOW_DISTANCE_M, 1.2)
        self.assertEqual(self.service.MAX_DISTANCE_M, 3.0)
        self.assertEqual(self.service.DISTANCE_MARKERS_M, (0.5, 1.0, 1.5, 2.0, 2.5))

    def test_lateral_offset_is_positive_to_the_right_of_image_center(self):
        offset = self.service.estimate_lateral_offset(600, 1000, 500.0, 2.0)

        self.assertAlmostEqual(offset, 0.4)

    def test_invalid_upward_ground_ray_has_no_distance(self):
        self.assertIsNone(self.service.estimate_ground_distance(-100, 720, 1100.0))

    def test_path_polygon_uses_service_owned_dimensions(self):
        polygon = self.service.make_path_polygon(1000, 600)

        self.assertEqual(polygon, [
            [40, 599],
            [390, 228],
            [610, 228],
            [960, 599],
        ])

    def test_person_crop_is_matched_and_returns_registered_name(self):
        face_service = Mock()
        face_service.detect_face.return_value = ((1, 2, 3, 4), "face-crop")
        face_service.match.return_value = {"face": {"name": "Harsha"}}

        class Frame:
            shape = (100, 200, 3)

            def __getitem__(self, region):
                return ("person-region", region)

        with patch.object(self.service, "_get_face_service", return_value=face_service):
            name = self.service._recognize_person(Frame(), -5, 5, 250, 80)

        self.assertEqual(name, "Harsha")
        face_service.detect_face.assert_called_once_with(
            ("person-region", (slice(5, 80), slice(0, 200)))
        )
        face_service.match.assert_called_once_with(
            "face-crop",
            confidence_threshold=self.service.FACE_CONFIDENCE_THRESHOLD,
        )

    def test_person_without_a_face_does_not_call_match(self):
        face_service = Mock()
        face_service.detect_face.return_value = (None, None)

        class Frame:
            shape = (100, 200, 3)

            def __getitem__(self, region):
                return "person-region"

        with patch.object(self.service, "_get_face_service", return_value=face_service):
            name = self.service._recognize_person(Frame(), 10, 10, 50, 80)

        self.assertIsNone(name)
        face_service.match.assert_not_called()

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

    def test_process_frame_returns_the_dashboard_stream_contract(self):
        service = self.service

        class Dashboard:
            def __setitem__(self, _region, _value):
                pass

        dashboard = Dashboard()
        camera_frame = SimpleNamespace(shape=(service.CAM_H, service.CAM_W, 3))
        camera_frame.copy = Mock(return_value=camera_frame)

        class Polygon:
            def astype(self, _dtype):
                return self

        service.cv2.INTER_AREA = 3
        service.cv2.FONT_HERSHEY_SIMPLEX = 0
        service.cv2.LINE_AA = 1
        service.cv2.resize = Mock(return_value=camera_frame)
        service.cv2.putText = Mock()
        service.np.float32 = "float32"
        service.np.uint8 = "uint8"
        service.np.full = Mock(return_value=dashboard)
        model = Mock(return_value=[SimpleNamespace(boxes=None)])

        with patch.object(service, "_get_model", return_value=model) as model_patch, \
                patch.object(
                    service, "_detect_registered_face",
                    return_value=(None, None, "FACE: NO FACE"),
                ), \
                patch.object(service, "make_path_polygon", return_value=Polygon()), \
                patch.object(service, "draw_classic_guidelines"), \
                patch.object(service, "draw_side_panel") as draw_side_panel:
            result, status = service.process_frame(SimpleNamespace(shape=(720, 1280, 3)))

        model_patch.assert_called_once()
        self.assertIs(result, dashboard)
        self.assertEqual(status, "GREEN - PATH CLEAR | FACE: NO FACE")
        draw_side_panel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
