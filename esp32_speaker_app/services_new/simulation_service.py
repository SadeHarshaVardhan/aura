"""AURA Pi web simulation based on the standalone prototype's geometry/dashboard.

Speed-ups for Raspberry Pi (vs the original version):
  * YOLO runs only every Nth frame; the last detections are reused in between.
  * Frames wider than PROC_WIDTH are downscaled before any work is done.
  * Face recognition results are cached per person for a couple of seconds.
  * result.plot() is gone: it redrew the OLD frame when results were reused.
    Boxes are now drawn directly on the current frame.
  * Optional NCNN model via AURA_SIM_MODEL (much faster than PyTorch on a Pi).

Environment variables:
  AURA_SIM_IMGSZ   YOLO input size            (default 320)
  AURA_SIM_SKIP    run YOLO every N frames    (default 3)
  AURA_SIM_WIDTH   max processing width in px (default 640)
  AURA_SIM_MODEL   path to a model, e.g. yolov8n_ncnn_model (default: yolov8n.pt)
  AURA_SIM_FACE_CONFIDENCE_THRESHOLD  LBPH match distance (default 90)
  AURA_SIM_DEBUG   set to 1 to print per-frame time in ms
"""

import math
import os
import time

import cv2
import numpy as np

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_model_override = os.environ.get("AURA_SIM_MODEL")
if _model_override:
    MODEL_FILE = _model_override if os.path.isabs(_model_override) else os.path.join(_BASE_DIR, _model_override)
else:
    MODEL_FILE = os.path.join(_BASE_DIR, "yolov8n.pt")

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

DASH_W, DASH_H = 640, 360
CAM_W, CAM_H = 450, 360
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

# Raspberry Pi: run YOLO on the CPU at a small size. Raise AURA_SIM_IMGSZ (e.g. 416 or 640)
# for better accuracy if your Pi keeps up.
IMG_SIZE = int(os.environ.get("AURA_SIM_IMGSZ", "320"))
DETECT_EVERY = max(1, int(os.environ.get("AURA_SIM_SKIP", "3")))
PROC_WIDTH = int(os.environ.get("AURA_SIM_WIDTH", "640"))
DEBUG = os.environ.get("AURA_SIM_DEBUG") == "1"

# Face recognition cache: a recognised person is not re-checked for FACE_TTL_S seconds.
FACE_TTL_S = 2.0
FACE_MATCH_PX = 80  # a cached face is reused if the person's box centre moved less than this
FACE_DETECT_WIDTH = 320
MAX_FACE_CROP_UPSCALE = 4.0

_model = None
_face_service = None
_face_recognition_error_logged = False

_frame_count = 0
_last_dets = []   # [(x1, y1, x2, y2, class_name, confidence), ...] from the last YOLO run
_face_cache = []  # [[cx, cy, name_or_None, timestamp], ...]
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
    cv2.polylines(frame, [polygon[0:2]], False, path_color, 2, cv2.LINE_AA)
    cv2.polylines(frame, [polygon[2:4]], False, path_color, 2, cv2.LINE_AA)

    bottom_half = width * BOTTOM_WIDTH_RATIO / 2.0
    top_half = width * TOP_WIDTH_RATIO / 2.0
    for distance_m in DISTANCE_MARKERS_M:
        marker_y = project_distance_to_y(distance_m, height, focal_px)
        if marker_y is None or not (top_y + 5 < marker_y < bottom_y - 5):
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
        cv2.line(frame, (left_x, marker_y), (right_x, marker_y), color, 2, cv2.LINE_AA)
        cv2.putText(
            frame, "{:.1f}m".format(distance_m), (min(width - 40, right_x + 4), marker_y + 4),
            cv2.FONT_HERSHEY_SIMPLEX, 0.34, color, 1, cv2.LINE_AA,
        )


def draw_corner_box(image, x1, y1, x2, y2, color, thickness=2):
    x1, y1, x2, y2 = map(int, (x1, y1, x2, y2))
    length = min(12, (x2 - x1) // 3, (y2 - y1) // 3)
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
        canvas, "VECTOR VIEW", (x0 + 10, 22),
        cv2.FONT_HERSHEY_SIMPLEX, 0.38, TEXT_MAIN, 1, cv2.LINE_AA,
    )
    cv2.putText(
        canvas, "{:.0f} FPS".format(fps), (x0 + width - 48, 18),
        cv2.FONT_HERSHEY_SIMPLEX, 0.30, TEXT_MUTED, 1, cv2.LINE_AA,
    )

    origin_x = x0 + width // 2
    origin_y = height - 60
    pixels_per_meter = 90
    for distance_m in DISTANCE_MARKERS_M:
        grid_y = int(origin_y - distance_m * pixels_per_meter)
        if grid_y > 35:
            cv2.line(canvas, (x0 + 14, grid_y), (x0 + width - 14, grid_y), (50, 55, 65), 1)
            cv2.putText(
                canvas, "{:.1f}".format(distance_m), (x0 + 16, grid_y - 2),
                cv2.FONT_HERSHEY_SIMPLEX, 0.27, TEXT_MUTED, 1,
            )

    lane_half_width = 32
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
    cv2.polylines(canvas, [lane], True, lane_color, 1)

    for item in path_objects:
        _, _, _, _, name, _, distance_m, lateral_m, _, _ = item
        object_x = int(np.clip(origin_x + lateral_m * 55, x0 + 20, x0 + width - 20))
        object_y = int(np.clip(origin_y - distance_m * pixels_per_meter, 40, origin_y - 5))
        if distance_m <= RED_DISTANCE_M:
            color = COLOR_RED
        elif distance_m <= YELLOW_DISTANCE_M:
            color = COLOR_YELLOW
        else:
            color = COLOR_GREEN
        cv2.rectangle(canvas, (object_x - 5, object_y - 5), (object_x + 5, object_y + 5), color, -1)
        cv2.putText(
            canvas, "{} {:.1f}".format(name[:4], distance_m), (object_x - 20, object_y - 8),
            cv2.FONT_HERSHEY_SIMPLEX, 0.25, TEXT_MAIN, 1,
        )

    cv2.rectangle(
        canvas, (origin_x - 10, origin_y + 4), (origin_x + 10, origin_y + 28),
        (210, 220, 235), -1,
    )
    bar_y = height - 20
    if closest_distance is None:
        status, color = "PATH CLEAR", COLOR_GREEN
    elif closest_distance <= RED_DISTANCE_M:
        status, color = "STOP {:.1f}m".format(closest_distance), COLOR_RED
    elif closest_distance <= YELLOW_DISTANCE_M:
        status, color = "CAUTION {:.1f}m".format(closest_distance), COLOR_YELLOW
    else:
        status, color = "OBJECT {:.1f}m".format(closest_distance), COLOR_GREEN
    cv2.rectangle(canvas, (x0 + 8, bar_y - 14), (x0 + width - 8, bar_y + 6), color, -1)
    cv2.putText(
        canvas, status, (x0 + 14, bar_y), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (10, 12, 15), 1,
    )


def _get_model():
    global _model
    if _model is None:
        from ultralytics import YOLO
        # task="detect" is needed when loading an exported (e.g. NCNN) model folder
        _model = YOLO(MODEL_FILE, task="detect")
    return _model


def _get_face_service():
    """Lazily imports face_service; cached as False after a failed import
    so a missing cv2.face module doesn't retry on every frame."""
    global _face_service
    if _face_service is False:
        return None
    if _face_service is None:
        try:
            from . import face_service
            _face_service = face_service
        except ImportError as exc:
            print("[simulation_service] face recognition unavailable:", exc)
            _face_service = False
            return None
    return _face_service


def _detect_registered_face(frame):
    """Detect and match a face using this app's registered face samples."""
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
        cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 1, cv2.LINE_AA,
    )


def _recognize_person(frame, x1, y1, x2, y2):
    """Crops a detected 'person' box and tries to identify them via
    face_service's registered faces. Returns the registered name,
    "Unknown" if a face is visible but not recognized, or None if no
    face is visible in the crop (e.g. back turned to the camera).

    Small person boxes are enlarged before Haar detection because full-body
    YOLO crops can otherwise leave the face below the detector's minimum size.
    """
    global _face_recognition_error_logged
    face_service = _get_face_service()
    if face_service is None:
        return None

    x1c, y1c = max(0, int(x1)), max(0, int(y1))
    x2c, y2c = min(frame.shape[1], int(x2)), min(frame.shape[0], int(y2))
    if x2c <= x1c or y2c <= y1c:
        return None

    try:
        person_crop = frame[y1c:y2c, x1c:x2c]
        crop_height, crop_width = person_crop.shape[:2]
        if crop_width < FACE_DETECT_WIDTH:
            scale = min(FACE_DETECT_WIDTH / float(crop_width), MAX_FACE_CROP_UPSCALE)
            person_crop = cv2.resize(
                person_crop,
                (max(1, int(crop_width * scale)), max(1, int(crop_height * scale))),
                interpolation=cv2.INTER_CUBIC,
            )

        box, face_crop = face_service.detect_face(person_crop)
        _face_recognition_error_logged = False
        if box is None:
            return None
        result = face_service.match(
            face_crop, confidence_threshold=FACE_CONFIDENCE_THRESHOLD
        )
    except Exception as exc:
        if not _face_recognition_error_logged:
            print("[simulation_service] face recognition failed:", exc)
            _face_recognition_error_logged = True
        return None
    return result["face"]["name"] if result else "Unknown"


def _recognize_person_cached(frame, x1, y1, x2, y2):
    """Same as _recognize_person, but reuses the answer for FACE_TTL_S seconds
    for a person who is still roughly in the same place."""
    now = time.time()
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0

    _face_cache[:] = [e for e in _face_cache if now - e[3] < FACE_TTL_S]

    for entry in _face_cache:
        if math.hypot(entry[0] - cx, entry[1] - cy) < FACE_MATCH_PX:
            entry[0], entry[1] = cx, cy  # follow the person; timestamp stays so it expires
            return entry[2]

    name = _recognize_person(frame, x1, y1, x2, y2)
    _face_cache.append([cx, cy, name, now])
    return name


def _detect(model, frame):
    """Runs YOLO and returns a plain list of detections (no reference to the frame)."""
    results = model(frame, conf=CONFIDENCE, imgsz=IMG_SIZE, device="cpu", verbose=False)
    result = results[0]
    dets = []
    if result.boxes is not None:
        for box in result.boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            class_name = model.names[int(box.cls[0])]
            dets.append((x1, y1, x2, y2, class_name, float(box.conf[0])))
    return dets


def process_frame(frame):
    """Processes one camera frame and returns its dashboard and status text."""
    global _frame_count, _last_dets, _previous_frame_time, _smoothed_fps
    t_start = time.time()

    model = _get_model()

    # Downscale big frames once, up front: everything below gets cheaper.
    if PROC_WIDTH > 0 and frame.shape[1] > PROC_WIDTH:
        scale = PROC_WIDTH / float(frame.shape[1])
        frame = cv2.resize(
            frame, (PROC_WIDTH, int(frame.shape[0] * scale)), interpolation=cv2.INTER_AREA
        )

    height, width = frame.shape[:2]
    focal_px = (width / 2.0) / math.tan(math.radians(HFOV_DEG) / 2.0)

    # Run YOLO only every DETECT_EVERY frames; reuse the last detections otherwise.
    if _frame_count % DETECT_EVERY == 0:
        _last_dets = _detect(model, frame)
    _frame_count += 1
    detections = _last_dets

    output = frame.copy()
    face_box, face_result, face_status = _detect_registered_face(frame)

    path_polygon = make_path_polygon(width, height)
    polygon_float = path_polygon.astype(np.float32)
    path_objects = []

    for x1, y1, x2, y2, class_name, confidence in detections:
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
            # Thin grey box for objects outside the path (replaces result.plot()).
            cv2.rectangle(output, (int(x1), int(y1)), (int(x2), int(y2)), (180, 180, 180), 1)
            cv2.putText(
                output, "{} {:.2f}".format(class_name, confidence),
                (int(x1), max(12, int(y1) - 5)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1, cv2.LINE_AA,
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

    draw_classic_guidelines(output, focal_px, closest_distance)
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
                face_name = _recognize_person_cached(frame, x1, y1, x2, y2)
            if face_name:
                display_name = face_name

        recognized_path_objects.append(
            (
                x1, y1, x2, y2, display_name, confidence, distance_m,
                lateral_m, foot_x, foot_y,
            )
        )
        label = "{} {:.2f} | {:.2f}m | {}".format(display_name, confidence, distance_m, warning)
        draw_corner_box(output, x1, y1, x2, y2, box_color, 2)
        label_y = int(y1) - 10 if y1 > 25 else int(y1) + 22
        cv2.putText(
            output, label, (int(x1), label_y),
            cv2.FONT_HERSHEY_SIMPLEX, 0.52, box_color, 2, cv2.LINE_AA,
        )
        cv2.circle(output, (int(foot_x), int(foot_y)), 4, (255, 255, 255), -1)

    cv2.putText(
        output, "AURA  |  REVERSE-STYLE VISION", (10, 28),
        cv2.FONT_HERSHEY_SIMPLEX, 0.52, (235, 240, 250), 1, cv2.LINE_AA,
    )
    _draw_registered_face(output, face_box, face_result)
    if face_status == "FACE SERVICE UNAVAILABLE":
        face_status_color = COLOR_RED
    elif face_result:
        face_status_color = COLOR_GREEN
    elif face_box:
        face_status_color = COLOR_YELLOW
    else:
        face_status_color = COLOR_BLUE
    cv2.putText(
        output, face_status, (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.38,
        face_status_color, 1, cv2.LINE_AA,
    )

    path_objects = recognized_path_objects
    now = time.time()
    if _previous_frame_time is not None:
        instant_fps = 1.0 / max(now - _previous_frame_time, 1e-6)
        _smoothed_fps = 0.85 * _smoothed_fps + 0.15 * instant_fps
    _previous_frame_time = now

    camera_display = cv2.resize(output, (CAM_W, CAM_H), interpolation=cv2.INTER_AREA)
    dashboard = np.full((DASH_H, DASH_W, 3), BG_DARK, dtype=np.uint8)
    dashboard[:CAM_H, :CAM_W] = camera_display
    draw_side_panel(
        dashboard, CAM_W, MAP_W, DASH_H, path_objects, closest_distance, _smoothed_fps
    )
    if DEBUG:
        print("[simulation_service] frame ms:", int((time.time() - t_start) * 1000))

    return dashboard, "{} | {}".format(status_text, face_status)
