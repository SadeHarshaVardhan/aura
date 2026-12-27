"""Standalone camera simulation for registered-face recognition."""

import time

import cv2
import numpy as np

from services import face_service

CAMERA_INDEX = 0
CAP_WIDTH = 1280
CAP_HEIGHT = 720

DASH_W, DASH_H = 1280, 720
CAM_W, CAM_H = 900, 720
PANEL_W = DASH_W - CAM_W

BG_DARK = (16, 17, 22)
PANEL_BG = (22, 24, 30)
TEXT_MAIN = (238, 240, 246)
TEXT_MUTED = (140, 145, 160)
COLOR_GREEN = (80, 220, 100)
COLOR_YELLOW = (0, 200, 255)
COLOR_BLUE = (90, 200, 255)

WINDOW_NAME = "AURA | Face Recognition Simulation"


def annotate_face(frame):
    """Return the annotated frame, match result, and recognition status."""
    box, face_crop = face_service.detect_face(frame)
    if box is None:
        cv2.putText(
            frame, "No face detected", (24, 44),
            cv2.FONT_HERSHEY_SIMPLEX, 0.75, COLOR_BLUE, 2, cv2.LINE_AA,
        )
        return frame, None, "NO FACE"

    result = face_service.match(face_crop)
    x, y, width, height = box
    if result:
        name = result["face"]["name"]
        color = COLOR_GREEN
        status = "RECOGNIZED"
        label = "Recognized: {}".format(name)
    else:
        color = COLOR_YELLOW
        status = "UNKNOWN"
        label = "Unknown face"

    cv2.rectangle(frame, (x, y), (x + width, y + height), color, 3)
    label_y = max(28, y - 12)
    cv2.putText(
        frame, label, (x, label_y),
        cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, 2, cv2.LINE_AA,
    )
    return frame, result, status


def fit_frame(frame, width, height):
    """Resize a camera frame without changing its aspect ratio."""
    source_height, source_width = frame.shape[:2]
    scale = min(width / float(source_width), height / float(source_height))
    fitted_width = max(1, int(round(source_width * scale)))
    fitted_height = max(1, int(round(source_height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(frame, (fitted_width, fitted_height), interpolation=interpolation)

    fitted = np.full((height, width, 3), BG_DARK, dtype=frame.dtype)
    left = (width - fitted_width) // 2
    top = (height - fitted_height) // 2
    fitted[top:top + fitted_height, left:left + fitted_width] = resized
    return fitted


def draw_side_panel(canvas, x0, width, height, face_result, status, fps, registered_faces):
    cv2.rectangle(canvas, (x0, 0), (x0 + width, height), PANEL_BG, -1)
    cv2.line(canvas, (x0, 0), (x0, height), (45, 50, 60), 1)
    cv2.putText(
        canvas, "FACE RECOGNITION", (x0 + 22, 38),
        cv2.FONT_HERSHEY_SIMPLEX, 0.62, TEXT_MAIN, 2, cv2.LINE_AA,
    )
    cv2.putText(
        canvas, "{:.1f} FPS".format(fps), (x0 + width - 95, 70),
        cv2.FONT_HERSHEY_SIMPLEX, 0.48, TEXT_MUTED, 1, cv2.LINE_AA,
    )

    if face_result:
        face = face_result["face"]
        status_color = COLOR_GREEN
        identity = face.get("name", "Unknown")
        user_type = face.get("user_type") or "Registered face"
        cv2.putText(
            canvas, "IDENTITY", (x0 + 28, 132),
            cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_MUTED, 1, cv2.LINE_AA,
        )
        cv2.putText(
            canvas, identity, (x0 + 28, 174),
            cv2.FONT_HERSHEY_SIMPLEX, 0.9, TEXT_MAIN, 2, cv2.LINE_AA,
        )
        cv2.putText(
            canvas, user_type, (x0 + 28, 202),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, TEXT_MUTED, 1, cv2.LINE_AA,
        )
    else:
        status_color = COLOR_YELLOW if status == "UNKNOWN" else COLOR_BLUE
        cv2.putText(
            canvas, "IDENTITY", (x0 + 28, 132),
            cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_MUTED, 1, cv2.LINE_AA,
        )
        if status == "UNKNOWN":
            identity = "Unknown face"
        elif status == "NO CAMERA":
            identity = "Camera unavailable"
        else:
            identity = "Waiting for a face"
        cv2.putText(
            canvas, identity, (x0 + 28, 174),
            cv2.FONT_HERSHEY_SIMPLEX, 0.72, TEXT_MAIN, 1, cv2.LINE_AA,
        )

    cv2.rectangle(canvas, (x0 + 20, 220), (x0 + width - 20, 260), status_color, -1)
    cv2.putText(
        canvas, status, (x0 + 34, 247),
        cv2.FONT_HERSHEY_SIMPLEX, 0.58, (10, 12, 15), 2, cv2.LINE_AA,
    )

    cv2.putText(
        canvas, "REGISTERED FACES ({})".format(len(registered_faces)), (x0 + 22, 310),
        cv2.FONT_HERSHEY_SIMPLEX, 0.52, TEXT_MAIN, 1, cv2.LINE_AA,
    )
    if registered_faces:
        for index, face in enumerate(registered_faces[:8]):
            y = 350 + index * 36
            cv2.circle(canvas, (x0 + 30, y - 5), 5, COLOR_GREEN, -1)
            cv2.putText(
                canvas, face.get("name", "Unnamed"), (x0 + 46, y),
                cv2.FONT_HERSHEY_SIMPLEX, 0.48, TEXT_MUTED, 1, cv2.LINE_AA,
            )
    else:
        cv2.putText(
            canvas, "No registered faces", (x0 + 28, 350),
            cv2.FONT_HERSHEY_SIMPLEX, 0.48, TEXT_MUTED, 1, cv2.LINE_AA,
        )

    cv2.putText(
        canvas, "Recognition uses registered AURA faces", (x0 + 22, height - 28),
        cv2.FONT_HERSHEY_SIMPLEX, 0.38, TEXT_MUTED, 1, cv2.LINE_AA,
    )


def create_sim_frame(width=CAM_W, height=CAM_H):
    """Show an idle preview when a camera is unavailable."""
    frame = np.full((height, width, 3), (35, 38, 45), dtype=np.uint8)
    cv2.rectangle(frame, (0, int(height * 0.52)), (width, height), (55, 58, 65), -1)
    cv2.putText(
        frame, "CAMERA UNAVAILABLE", (30, 55),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (180, 190, 210), 2, cv2.LINE_AA,
    )
    cv2.putText(
        frame, "Face recognition is idle", (30, 90),
        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (140, 150, 165), 1, cv2.LINE_AA,
    )
    return frame


def main():
    registered_faces = face_service.list_faces()
    cap = cv2.VideoCapture(CAMERA_INDEX)
    use_camera = cap.isOpened()

    if not use_camera:
        print("Camera not found; showing the idle recognition preview.")
    else:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAP_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAP_HEIGHT)
        print("Camera opened.")

    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW_NAME, DASH_W, DASH_H)

    previous_time = time.time()
    fps = 0.0
    print("Running face recognition. Press Q or ESC to quit.")

    try:
        while True:
            if use_camera:
                ret, frame = cap.read()
                if not ret:
                    use_camera = False
                    continue
                camera_frame, face_result, status = annotate_face(frame)
                camera_frame = fit_frame(camera_frame, CAM_W, CAM_H)
            else:
                camera_frame = create_sim_frame()
                face_result = None
                status = "NO CAMERA"

            cv2.rectangle(camera_frame, (12, 12), (370, 48), (18, 20, 26), -1)
            cv2.putText(
                camera_frame, "AURA  |  REGISTERED FACE RECOGNITION", (22, 37),
                cv2.FONT_HERSHEY_SIMPLEX, 0.50, TEXT_MAIN, 1, cv2.LINE_AA,
            )

            now = time.time()
            delta = now - previous_time
            previous_time = now
            if delta > 0:
                instant_fps = 1.0 / delta
                fps = 0.85 * fps + 0.15 * instant_fps if fps > 0 else instant_fps

            dashboard = np.full((DASH_H, DASH_W, 3), BG_DARK, dtype=np.uint8)
            dashboard[:CAM_H, :CAM_W] = camera_frame
            draw_side_panel(
                dashboard, CAM_W, PANEL_W, DASH_H,
                face_result, status, fps, registered_faces,
            )

            cv2.imshow(WINDOW_NAME, dashboard)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
        print("Closed.")


if __name__ == "__main__":
    main()
