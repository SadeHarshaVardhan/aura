"""AURA web simulation using the standalone prototype's geometry and dashboard."""

import math
import os
import time

import cv2
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_FILE = os.path.join(BASE_DIR, "yolov8n.pt")

CAMERA_HEIGHT_M = 0.35
CAMERA_PITCH_DEG = 12.0
HFOV_DEG = 70.0
CONFIDENCE = 0.40
FACE_CONFIDENCE_THRESHOLD = float(
    os.environ.get("AURA_SIM_FACE_CONFIDENCE_THRESHOLD", "90.0")
)
HORIZON_RATIO = 0.38
BOTTOM_WIDTH_RATIO = 0.92
TOP_WIDTH_RATIO = 0.22
RED_DISTANCE_M = 0.6
YELLOW_DISTANCE_M = 1.2
MAX_DISTANCE_M = 3.0
DISTANCE_MARKERS_M = (0.5, 1.0, 1.5, 2.0, 2.5)

DASH_W, DASH_H = 1280, 720
CAM_W, CAM_H = 900, 720
MAP_W = DASH_W - CAM_W
BG_DARK = (16, 17, 22)
PANEL_BG = (22, 24, 30)
TEXT_MAIN = (238, 240, 246)
TEXT_MUTED = (140, 145, 160)
COLOR_GREEN = (80, 220, 100)
COLOR_YELLOW = (0, 200, 255)
COLOR_RED = (50, 50, 240)
COLOR_BLUE = (90, 200, 255)
EGO_BLUE = (255, 160, 40)

_model = None
_face_service = None
_previous_frame_time = None
_smoothed_fps = 0.0


def estimate_ground_distance(
    pixel_y, image_height, focal_px, height_m=CAMERA_HEIGHT_M, pitch_deg=CAMERA_PITCH_DEG
):
    """Approximate ground distance to a point at the bottom of a detection."""
    center_y = image_height / 2.0
    image_ray_angle = math.atan((pixel_y - center_y) / focal_px)
    depression_angle = math.radians(pitch_deg) + image_ray_angle
    angle_degrees = math.degrees(depression_angle)

    if angle_degrees < 1.0 or angle_degrees > 85.0:
        return None

    distance = height_m / math.tan(depression_angle)
    if not math.isfinite(distance) or distance <= 0:
        return None
    return distance


def estimate_lateral_offset(pixel_x, image_width, focal_px, distance_m):
    center_x = image_width / 2.0
    return ((pixel_x - center_x) / focal_px) * distance_m


def project_distance_to_y(
    distance_m, image_height, focal_px, height_m=CAMERA_HEIGHT_M, pitch_deg=CAMERA_PITCH_DEG
):
    """Project a ground distance onto an image row using this service's model."""
    if distance_m <= 0:
        return None

    center_y = image_height / 2.0
    depression_angle = math.atan(height_m / distance_m)
    image_ray_angle = depression_angle - math.radians(pitch_deg)
    pixel_y = center_y + focal_px * math.tan(image_ray_angle)
    if not math.isfinite(pixel_y):
        return None
    return int(round(pixel_y))


def make_path_polygon(width, height):
    center_x = width // 2
    top_y = int(height * HORIZON_RATIO)
    bottom_y = height - 1
    bottom_half = int(width * BOTTOM_WIDTH_RATIO / 2)
    top_half = int(width * TOP_WIDTH_RATIO / 2)
    return np.array([
        [center_x - bottom_half, bottom_y],
        [center_x - top_half, top_y],
        [center_x + top_half, top_y],
        [center_x + bottom_half, bottom_y],
    ], dtype=np.int32)


def draw_classic_guidelines(frame, focal_px, closest_distance=None):
    height, width = frame.shape[:2]
    center_x = width // 2
    top_y = int(height * HORIZON_RATIO)
    bottom_y = height - 1
    polygon = make_path_polygon(width, height)

    if closest_distance is None:
        path_color = (90, 200, 255)
    elif closest_distance <= RED_DISTANCE_M:
        path_color = COLOR_RED
    elif closest_distance <= YELLOW_DISTANCE_M:
        path_color = COLOR_YELLOW
    else:
        path_color = COLOR_GREEN

    overlay = frame.copy()
    cv2.fillPoly(overlay, [polygon], path_color)
    cv2.addWeighted(overlay, 0.18, frame, 0.82, 0, frame)
    cv2.polylines(frame, [polygon[0:2]], False, path_color, 4, cv2.LINE_AA)
    cv2.polylines(frame, [polygon[2:4]], False, path_color, 4, cv2.LINE_AA)

    bottom_half = width * BOTTOM_WIDTH_RATIO / 2.0
    top_half = width * TOP_WIDTH_RATIO / 2.0
    for distance_m in DISTANCE_MARKERS_M:
        marker_y = project_distance_to_y(distance_m, height, focal_px)
        if marker_y is None or not (top_y + 10 < marker_y < bottom_y - 10):
            continue
        fraction = (bottom_y - marker_y) / max(1.0, bottom_y - top_y)
        half_width = bottom_half + (top_half - bottom_half) * fraction
        left_x = max(0, int(center_x - half_width))
        right_x = min(width - 1, int(center_x + half_width))
        if distance_m <= RED_DISTANCE_M:
            color = COLOR_RED
        elif distance_m <= YELLOW_DISTANCE_M:
            color = COLOR_YELLOW
        else:
            color = COLOR_GREEN
        cv2.line(frame, (left_x, marker_y), (right_x, marker_y), color, 3, cv2.LINE_AA)
        cv2.putText(
            frame, "{:.1f}m".format(distance_m), (right_x + 8, marker_y + 5),
            cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1, cv2.LINE_AA,
        )


def draw_corner_box(image, x1, y1, x2, y2, color, thickness=2):
    x1, y1, x2, y2 = map(int, (x1, y1, x2, y2))
    length = min(18, (x2 - x1) // 3, (y2 - y1) // 3)
    corners = (
        ((x1, y1), (x1 + length, y1)), ((x1, y1), (x1, y1 + length)),
        ((x2, y1), (x2 - length, y1)), ((x2, y1), (x2, y1 + length)),
        ((x1, y2), (x1 + length, y2)), ((x1, y2), (x1, y2 - length)),
        ((x2, y2), (x2 - length, y2)), ((x2, y2), (x2, y2 - length)),
    )
    for start, end in corners:
        cv2.line(image, start, end, color, thickness, cv2.LINE_AA)


def draw_side_panel(canvas, x0, width, height, path_objects, closest_distance, fps):
    cv2.rectangle(canvas, (x0, 0), (x0 + width, height), PANEL_BG, -1)
    cv2.line(canvas, (x0, 0), (x0, height), (45, 50, 60), 1)
    cv2.putText(
        canvas, "VECTOR VIEW", (x0 + 22, 38),
        cv2.FONT_HERSHEY_SIMPLEX, 0.65, TEXT_MAIN, 2, cv2.LINE_AA,
    )
    cv2.putText(
        canvas, "{:.1f} FPS".format(fps), (x0 + width - 95, 36),
        cv2.FONT_HERSHEY_SIMPLEX, 0.50, TEXT_MUTED, 1, cv2.LINE_AA,
    )

    origin_x = x0 + width // 2
    origin_y = height - 120
    pixels_per_meter = 180
    for distance_m in DISTANCE_MARKERS_M:
        grid_y = int(origin_y - distance_m * pixels_per_meter)
        if grid_y > 70:
            cv2.line(canvas, (x0 + 30, grid_y), (x0 + width - 30, grid_y), (50, 55, 65), 1)
            cv2.putText(
                canvas, "{:.1f}m".format(distance_m), (x0 + 32, grid_y - 5),
                cv2.FONT_HERSHEY_SIMPLEX, 0.40, TEXT_MUTED, 1,
            )

    lane_half_width = 65
    lane_top_y = int(origin_y - MAX_DISTANCE_M * pixels_per_meter)
    if closest_distance is not None and closest_distance <= RED_DISTANCE_M:
        lane_color = COLOR_RED
    elif closest_distance is not None and closest_distance <= YELLOW_DISTANCE_M:
        lane_color = COLOR_YELLOW
    else:
        lane_color = EGO_BLUE
    lane = np.array([
        [origin_x - lane_half_width, origin_y],
        [origin_x - lane_half_width, lane_top_y],
        [origin_x + lane_half_width, lane_top_y],
        [origin_x + lane_half_width, origin_y],
    ], np.int32)
    overlay = canvas.copy()
    cv2.fillPoly(overlay, [lane], lane_color)
    cv2.addWeighted(overlay, 0.15, canvas, 0.85, 0, canvas)
    cv2.polylines(canvas, [lane], True, lane_color, 2)

    for item in path_objects:
        _, _, _, _, name, _, distance_m, lateral_m, _, _ = item
        object_x = int(np.clip(origin_x + lateral_m * 110, x0 + 40, x0 + width - 40))
        object_y = int(np.clip(origin_y - distance_m * pixels_per_meter, 80, origin_y - 10))
        if distance_m <= RED_DISTANCE_M:
            color = COLOR_RED
        elif distance_m <= YELLOW_DISTANCE_M:
            color = COLOR_YELLOW
        else:
            color = COLOR_GREEN
        cv2.rectangle(canvas, (object_x - 9, object_y - 9), (object_x + 9, object_y + 9), color, -1)
        cv2.putText(
            canvas, "{} {:.1f}".format(name[:5], distance_m), (object_x - 24, object_y - 13),
            cv2.FONT_HERSHEY_SIMPLEX, 0.38, TEXT_MAIN, 1,
        )

    cv2.rectangle(
        canvas, (origin_x - 20, origin_y + 8), (origin_x + 20, origin_y + 55),
        (210, 220, 235), -1,
    )
    bar_y = height - 40
    if closest_distance is None:
        status, color = "PATH CLEAR", COLOR_GREEN
    elif closest_distance <= RED_DISTANCE_M:
        status, color = "STOP  {:.2f} m".format(closest_distance), COLOR_RED
    elif closest_distance <= YELLOW_DISTANCE_M:
        status, color = "CAUTION  {:.2f} m".format(closest_distance), COLOR_YELLOW
    else:
        status, color = "OBJECT  {:.2f} m".format(closest_distance), COLOR_GREEN
    cv2.rectangle(canvas, (x0 + 20, bar_y - 22), (x0 + width - 20, bar_y + 10), color, -1)
    cv2.putText(
        canvas, status, (x0 + 32, bar_y), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (10, 12, 15), 2,
    )


def _get_model():
    global _model
    if _model is None:
        from ultralytics import YOLO
        _model = YOLO(MODEL_FILE)
    return _model


def _get_face_service():
    """Lazily imports face_service; cached as False after a failed import
    so a missing cv2.face module doesn't retry on every frame."""
    global _face_service
    if _face_service is False:
        return None
    if _face_service is None:
        try:
            from services import face_service
            _face_service = face_service
        except ImportError as exc:
            print("[simulation_service] face recognition unavailable:", exc)
            _face_service = False
            return None
    return _face_service


def _detect_registered_face(frame):
    """Detect and match a face using the same registered samples as Vision."""
    face_service = _get_face_service()
    if face_service is None:
        return None, None, "FACE SERVICE UNAVAILABLE"

    face_box, face_crop = face_service.detect_face(frame)
    if face_box is None:
        return None, None, "FACE: NO FACE"

    result = face_service.match(
        face_crop, confidence_threshold=FACE_CONFIDENCE_THRESHOLD
    )
    if result:
        return face_box, result, "FACE: {}".format(result["face"]["name"])
    return face_box, None, "FACE: UNKNOWN"


def _draw_registered_face(frame, face_box, result):
    if face_box is None:
        return

    x, y, width, height = map(int, face_box)
    color = COLOR_GREEN if result else COLOR_YELLOW
    label = result["face"]["name"] if result else "Unknown face"
    cv2.rectangle(frame, (x, y), (x + width, y + height), color, 2)
    cv2.putText(
        frame, label, (x, max(24, y - 8)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 2, cv2.LINE_AA,
    )


def _recognize_person(frame, x1, y1, x2, y2):
    """Crops a detected 'person' box and tries to identify them via
    face_service's registered faces. Returns the registered name,
    "Unknown" if a face is visible but not recognized, or None if no
    face is visible in the crop (e.g. back turned to the camera)."""
    face_service = _get_face_service()
    if face_service is None:
        return None

    x1c, y1c = max(0, int(x1)), max(0, int(y1))
    x2c, y2c = min(frame.shape[1], int(x2)), min(frame.shape[0], int(y2))
    if x2c <= x1c or y2c <= y1c:
        return None

    try:
        box, face_crop = face_service.detect_face(frame[y1c:y2c, x1c:x2c])
        if box is None:
            return None
        result = face_service.match(
            face_crop, confidence_threshold=FACE_CONFIDENCE_THRESHOLD
        )
    except Exception:
        return None
    return result["face"]["name"] if result else "Unknown"


def process_frame(frame):
    """Returns the annotated frame and its path-safety status text."""
    global _previous_frame_time, _smoothed_fps

    model = _get_model()
    camera_frame = cv2.resize(frame, (CAM_W, CAM_H))
    height, width = camera_frame.shape[:2]
    focal_px = (width / 2.0) / math.tan(math.radians(HFOV_DEG) / 2.0)
    face_box, face_result, face_status = _detect_registered_face(camera_frame)

    result = model(camera_frame, conf=CONFIDENCE, verbose=False)[0]
    path_polygon = make_path_polygon(width, height)
    polygon_float = path_polygon.astype(np.float32)
    path_objects = []

    if result.boxes is not None:
        for box in result.boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            class_id = int(box.cls[0])
            class_name = model.names[class_id]
            confidence = float(box.conf[0])
            foot_x = (x1 + x2) / 2.0
            foot_y = y2
            distance_m = estimate_ground_distance(
                foot_y, height, focal_px, CAMERA_HEIGHT_M, CAMERA_PITCH_DEG
            )
            if distance_m is None or distance_m > MAX_DISTANCE_M:
                continue

            inside_path = cv2.pointPolygonTest(
                polygon_float, (float(foot_x), float(foot_y)), False
            ) >= 0
            if not inside_path:
                cv2.rectangle(
                    camera_frame, (int(x1), int(y1)), (int(x2), int(y2)),
                    (120, 120, 120), 1,
                )
                continue

            lateral_m = estimate_lateral_offset(foot_x, width, focal_px, distance_m)
            path_objects.append(
                (
                    x1, y1, x2, y2, class_name, confidence, distance_m,
                    lateral_m, foot_x, foot_y,
                )
            )

    closest_distance = min((item[6] for item in path_objects), default=None)
    if closest_distance is None:
        status_text = "GREEN - PATH CLEAR"
    elif closest_distance <= RED_DISTANCE_M:
        status_text = "RED - STOP! OBJECT AT {:.2f} m".format(closest_distance)
    elif closest_distance <= YELLOW_DISTANCE_M:
        status_text = "YELLOW - CAUTION! OBJECT AT {:.2f} m".format(closest_distance)
    else:
        status_text = "GREEN - OBJECT AT SAFE DISTANCE ({:.2f} m)".format(closest_distance)

    draw_classic_guidelines(camera_frame, focal_px, closest_distance)
    recognized_path_objects = []
    for (
        x1, y1, x2, y2, class_name, confidence, distance_m,
        lateral_m, foot_x, foot_y,
    ) in path_objects:
        if distance_m <= RED_DISTANCE_M:
            box_color = COLOR_RED
            warning = "STOP"
        elif distance_m <= YELLOW_DISTANCE_M:
            box_color = COLOR_YELLOW
            warning = "CAUTION"
        else:
            box_color = COLOR_GREEN
            warning = "SAFE"

        display_name = class_name
        if class_name == "person":
            face_matches_person = (
                face_box is not None
                and x1 <= face_box[0] + face_box[2] / 2 <= x2
                and y1 <= face_box[1] + face_box[3] / 2 <= y2
            )
            if face_matches_person:
                face_name = face_result["face"]["name"] if face_result else "Unknown"
            else:
                face_name = _recognize_person(camera_frame, x1, y1, x2, y2)
            if face_name:
                display_name = face_name

        recognized_path_objects.append((
            x1, y1, x2, y2, display_name, confidence, distance_m,
            lateral_m, foot_x, foot_y,
        ))
        label = "{} {:.2f} | {:.2f}m | {}".format(display_name, confidence, distance_m, warning)
        draw_corner_box(camera_frame, x1, y1, x2, y2, box_color, 2)
        label_y = int(y1) - 10 if y1 > 25 else int(y1) + 22
        cv2.putText(
            camera_frame, label, (int(x1), label_y),
            cv2.FONT_HERSHEY_SIMPLEX, 0.52, box_color, 2, cv2.LINE_AA,
        )
        cv2.circle(camera_frame, (int(foot_x), int(foot_y)), 4, (255, 255, 255), -1)

    path_objects = recognized_path_objects
    _draw_registered_face(camera_frame, face_box, face_result)
    cv2.putText(
        camera_frame, "AURA  |  REVERSE-STYLE VISION", (18, 38),
        cv2.FONT_HERSHEY_SIMPLEX, 0.72, (235, 240, 250), 2, cv2.LINE_AA,
    )
    if face_status == "FACE SERVICE UNAVAILABLE":
        face_status_color = COLOR_RED
    elif face_result:
        face_status_color = COLOR_GREEN
    elif face_box:
        face_status_color = COLOR_YELLOW
    else:
        face_status_color = COLOR_BLUE
    cv2.putText(
        camera_frame, face_status, (18, 66),
        cv2.FONT_HERSHEY_SIMPLEX, 0.48, face_status_color, 1, cv2.LINE_AA,
    )

    now = time.time()
    if _previous_frame_time is not None:
        instant_fps = 1.0 / max(now - _previous_frame_time, 1e-6)
        _smoothed_fps = 0.85 * _smoothed_fps + 0.15 * instant_fps
    _previous_frame_time = now

    dashboard = np.full((DASH_H, DASH_W, 3), BG_DARK, dtype=np.uint8)
    dashboard[:CAM_H, :CAM_W] = camera_frame
    draw_side_panel(
        dashboard, CAM_W, MAP_W, DASH_H, path_objects, closest_distance, _smoothed_fps
    )
    return dashboard, "{} | {}".format(status_text, face_status)
