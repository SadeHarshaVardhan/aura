"""AURA Phase 3 - Simulation mode: per-frame obstacle-distance overlay.

Reuses the pure geometry/drawing helpers from sim3u.py (the standalone
CLI prototype) unchanged, and does the same per-frame work as
sim3u.main()'s loop body - minus cv2.imshow/waitKey, since frames are
streamed to the browser by camera_service instead of a native window.
"""

import math
import os

import cv2
import numpy as np

import sim3u
from sim3u import (
    BOTTOM_WIDTH_RATIO,
    CONFIDENCE,
    DISTANCE_MARKERS_M,
    HFOV_DEG,
    HORIZON_RATIO,
    MAX_DISTANCE_M,
    MODEL_PATH,
    ORANGE_DISTANCE_M,
    RED_DISTANCE_M,
    TOP_WIDTH_RATIO,
    draw_path_overlay,
    estimate_ground_distance,
    make_path_polygon,
    project_distance_to_y,
)

MODEL_FILE = os.path.join(os.path.dirname(os.path.abspath(sim3u.__file__)), MODEL_PATH)

# Raspberry Pi: run YOLO on the CPU at a small size. Raise AURA_SIM_IMGSZ (e.g. 416 or 640)
# for better accuracy if your Pi keeps up.
IMG_SIZE = int(os.environ.get("AURA_SIM_IMGSZ", "320"))

_model = None
_face_service = None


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
            from . import face_service
            _face_service = face_service
        except Exception as exc:
            print("[simulation_service] face recognition unavailable:", exc)
            _face_service = False
            return None
    return _face_service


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
        result = face_service.match(face_crop)
    except Exception:
        return None
    return result["face"]["name"] if result else "Unknown"


def process_frame(frame):
    """Mirrors sim3u.main()'s per-frame body. Returns (annotated_frame, status_text)."""
    model = _get_model()
    height, width = frame.shape[:2]
    center_x = width // 2
    focal_px = (width / 2.0) / math.tan(math.radians(HFOV_DEG) / 2.0)

    results = model(frame, conf=CONFIDENCE, imgsz=IMG_SIZE, device="cpu", verbose=False)
    result = results[0]
    output = result.plot()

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
            inside_path = cv2.pointPolygonTest(
                polygon_float, (float(foot_x), float(foot_y)), False
            ) >= 0
            if not inside_path:
                continue

            distance_m = estimate_ground_distance(foot_y, height, focal_px)
            if distance_m is None or distance_m > MAX_DISTANCE_M:
                continue

            path_objects.append(
                (x1, y1, x2, y2, class_name, confidence, distance_m, foot_x, foot_y)
            )

    closest_distance = min((item[6] for item in path_objects), default=None)
    if closest_distance is None:
        path_color = (0, 255, 0)
        status_text = "GREEN - NO OBJECT DETECTED IN PATH"
    elif closest_distance <= RED_DISTANCE_M:
        path_color = (0, 0, 255)
        status_text = "RED - STOP! OBJECT AT {:.2f} m".format(closest_distance)
    elif closest_distance <= ORANGE_DISTANCE_M:
        path_color = (0, 165, 255)
        status_text = "ORANGE - CAUTION! OBJECT AT {:.2f} m".format(closest_distance)
    else:
        path_color = (0, 255, 0)
        status_text = "GREEN - OBJECT AT SAFE DISTANCE ({:.2f} m)".format(closest_distance)

    output = draw_path_overlay(output, path_polygon, path_color)

    top_y = int(height * HORIZON_RATIO)
    cv2.line(output, (center_x, height - 1), (center_x, top_y), (255, 255, 255), 1, cv2.LINE_AA)

    for distance_m in DISTANCE_MARKERS_M:
        marker_y = project_distance_to_y(distance_m, height, focal_px)
        if marker_y is None or not (top_y < marker_y < height):
            continue
        fraction = (height - 1 - marker_y) / max(1.0, height - 1 - top_y)
        bottom_half = width * BOTTOM_WIDTH_RATIO / 2.0
        top_half = width * TOP_WIDTH_RATIO / 2.0
        half_width = bottom_half + (top_half - bottom_half) * fraction
        left_x = max(0, int(center_x - half_width))
        right_x = min(width - 1, int(center_x + half_width))

        cv2.line(output, (left_x, marker_y), (right_x, marker_y), path_color, 1, cv2.LINE_AA)
        cv2.putText(
            output, "{:.1f}m".format(distance_m),
            (min(width - 55, right_x + 5), marker_y - 4),
            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA,
        )

    for x1, y1, x2, y2, class_name, confidence, distance_m, foot_x, foot_y in path_objects:
        if distance_m <= RED_DISTANCE_M:
            box_color = (0, 0, 255)
            warning = "STOP"
        elif distance_m <= ORANGE_DISTANCE_M:
            box_color = (0, 165, 255)
            warning = "CAUTION"
        else:
            box_color = (0, 255, 0)
            warning = "SAFE"

        display_name = class_name
        if class_name == "person":
            face_name = _recognize_person(frame, x1, y1, x2, y2)
            if face_name:
                display_name = face_name

        label = "{} {:.2f} | {:.2f}m | {}".format(display_name, confidence, distance_m, warning)
        cv2.rectangle(output, (int(x1), int(y1)), (int(x2), int(y2)), box_color, 2)
        label_y = int(y1) - 10 if y1 > 25 else int(y1) + 22
        cv2.putText(
            output, label, (int(x1), label_y),
            cv2.FONT_HERSHEY_SIMPLEX, 0.52, box_color, 2, cv2.LINE_AA,
        )
        cv2.circle(output, (int(foot_x), int(foot_y)), 4, (255, 255, 255), -1)

    cv2.putText(
        output, "AURA AI VISION - YOLOv8n", (10, 28),
        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2, cv2.LINE_AA,
    )
    cv2.putText(output, status_text, (10, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.58, path_color, 2, cv2.LINE_AA)
    cv2.putText(
        output, "Objects in path: {}".format(len(path_objects)), (10, 88),
        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA,
    )

    return output, status_text
