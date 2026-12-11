"""
camera_service.py — Raspberry Pi camera + YOLO vehicle-detection service.

Standalone copy for the Pi. Same camera/YOLO/Flask pipeline as the
project's campi.py, plus a /status JSON endpoint so esp32_service.py
(or anything else running on the Pi) can read the vehicle counts
over HTTP instead of importing this file directly.

Run on the Pi:
    python3 camera_service.py
Open:
    http://<PI_IP>:5000/           (video page)
    http://<PI_IP>:5000/status     (JSON vehicle counts)
"""

import cv2
import time
import threading
from collections import Counter, deque

from flask import Flask, Response, jsonify, render_template_string
from ultralytics import YOLO


# ============================================================
# FLASK
# ============================================================

app = Flask(__name__)


# ============================================================
# YOLO MODEL
# ============================================================

MODEL_PATH = "yolov8n.pt"

print("[INFO] Loading YOLO model...")
model = YOLO(MODEL_PATH)
print("[INFO] YOLO model loaded.")


# ============================================================
# CAMERA
# ============================================================

camera = cv2.VideoCapture(0)

camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

# Keep only the newest camera frame
camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

if not camera.isOpened():
    raise RuntimeError(
        "Camera not available. Check USB camera connection/index."
    )


# ============================================================
# THREADING
# ============================================================

lock = threading.Lock()

latest_frame = None
latest_jpeg = None

running = True


# ============================================================
# VEHICLE CLASSES
# ============================================================

# COCO classes
# 2 = car
# 3 = motorcycle
# 5 = bus
# 7 = truck

vehicle_classes = [2, 3, 5, 7]


# ============================================================
# DETECTION SETTINGS
# ============================================================

IMG_SIZE = 320
CONFIDENCE = 0.45

# How many seconds of detections are considered
# before deciding the stable vehicle count.
STABILITY_WINDOW = 3.0

# Minimum number of samples required before
# calculating a stable count.
MIN_SAMPLES = 5


# ============================================================
# SHARED VALUES
# ============================================================

current_vehicle_count = 0
stable_vehicle_count = 0

detection_fps = 0.0

status_text = "Waiting for camera..."

count_history = deque()


# ============================================================
# CAMERA CAPTURE THREAD
# ============================================================

def capture_loop():

    global latest_frame

    print("[INFO] Camera capture thread started.")

    while running:

        ok, frame = camera.read()

        if ok:

            # Always replace the old frame.
            # This prevents frame backlog/lag.
            with lock:
                latest_frame = frame

        else:

            time.sleep(0.02)


# ============================================================
# STABLE COUNT CALCULATION
# ============================================================

def calculate_stable_count():

    global stable_vehicle_count

    now = time.perf_counter()

    # Remove samples older than stability window
    while count_history:

        timestamp, count = count_history[0]

        if now - timestamp <= STABILITY_WINDOW:
            break

        count_history.popleft()

    if len(count_history) < MIN_SAMPLES:
        return stable_vehicle_count

    counts = [count for _, count in count_history]

    # Most frequently observed vehicle count
    most_common = Counter(counts).most_common(1)

    if most_common:

        candidate_count = most_common[0][0]

        stable_vehicle_count = candidate_count

    return stable_vehicle_count


# ============================================================
# YOLO DETECTION THREAD
# ============================================================

def detection_loop():

    global latest_jpeg
    global detection_fps
    global current_vehicle_count
    global stable_vehicle_count
    global status_text

    previous_time = time.perf_counter()

    print("[INFO] Detection thread started.")

    while running:

        # Get newest frame
        with lock:
            frame = latest_frame

        if frame is None:

            time.sleep(0.02)
            continue

        # Make a copy so camera thread can continue
        frame = frame.copy()


        # ----------------------------------------------------
        # YOLO
        # ----------------------------------------------------

        result = model.predict(
            frame,
            imgsz=IMG_SIZE,
            conf=CONFIDENCE,
            classes=vehicle_classes,
            device="cpu",
            verbose=False
        )[0]


        # ----------------------------------------------------
        # CURRENT VEHICLE COUNT
        # ----------------------------------------------------

        current_vehicle_count = len(result.boxes)


        # ----------------------------------------------------
        # STORE COUNT FOR STABILITY ANALYSIS
        # ----------------------------------------------------

        now = time.perf_counter()

        count_history.append(
            (now, current_vehicle_count)
        )


        # ----------------------------------------------------
        # CALCULATE STABLE COUNT
        # ----------------------------------------------------

        stable_vehicle_count = calculate_stable_count()


        # ----------------------------------------------------
        # STATUS
        # ----------------------------------------------------

        if len(count_history) < MIN_SAMPLES:

            status_text = "Collecting vehicle data..."

        else:

            status_text = "Stable vehicle count"


        # ----------------------------------------------------
        # DRAW YOLO RESULTS
        # ----------------------------------------------------

        output = result.plot()


        # ----------------------------------------------------
        # FPS
        # ----------------------------------------------------

        current_time = time.perf_counter()

        elapsed = current_time - previous_time

        previous_time = current_time

        if elapsed > 0:

            detection_fps = 1.0 / elapsed


        # ----------------------------------------------------
        # DISPLAY INFORMATION
        # ----------------------------------------------------

        cv2.rectangle(
            output,
            (0, 0),
            (640, 125),
            (0, 0, 0),
            -1
        )


        cv2.putText(
            output,
            f"Current Vehicles: {current_vehicle_count}",
            (15, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 255),
            2
        )


        cv2.putText(
            output,
            f"Stable Vehicles: {stable_vehicle_count}",
            (15, 62),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (0, 255, 0),
            2
        )


        cv2.putText(
            output,
            f"Detection FPS: {detection_fps:.1f}",
            (15, 94),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2
        )


        cv2.putText(
            output,
            status_text,
            (15, 117),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (200, 200, 200),
            1
        )


        # ----------------------------------------------------
        # ENCODE JPEG
        # ----------------------------------------------------

        ok, buffer = cv2.imencode(
            ".jpg",
            output,
            [
                cv2.IMWRITE_JPEG_QUALITY,
                60
            ]
        )


        if ok:

            with lock:

                latest_jpeg = buffer.tobytes()


# ============================================================
# FLASK VIDEO STREAM
# ============================================================

def generate_stream():

    while running:

        with lock:

            data = latest_jpeg

        if data is None:

            time.sleep(0.02)
            continue


        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n\r\n"
            + data
            + b"\r\n"
        )


# ============================================================
# WEB PAGE
# ============================================================

PAGE = """
<!DOCTYPE html>

<html>

<head>

    <title>
        Raspberry Pi Traffic Control AI
    </title>

    <meta
        name="viewport"
        content="width=device-width, initial-scale=1"
    >

    <style>

        body {

            background: #111;

            color: white;

            text-align: center;

            font-family: Arial, sans-serif;

            margin: 0;

            padding: 20px;

        }


        h2 {

            margin-bottom: 20px;

        }


        .camera {

            width: 95%;

            max-width: 850px;

            border-radius: 10px;

            border: 2px solid #333;

        }


        .info {

            margin-top: 15px;

            font-size: 18px;

        }

    </style>

</head>


<body>

    <h2>
        🚦 Raspberry Pi Traffic Control AI
    </h2>


    <img
        class="camera"
        src="/video_feed"
    >


    <div class="info">

        <p>
            YOLO Vehicle Detection
        </p>

        <p>
            Raspberry Pi 4B
        </p>

    </div>


</body>

</html>
"""


# ============================================================
# HOME
# ============================================================

@app.route("/")
def home():

    return render_template_string(PAGE)


# ============================================================
# VIDEO FEED
# ============================================================

@app.route("/video_feed")
def video_feed():

    return Response(
        generate_stream(),

        mimetype=(
            "multipart/x-mixed-replace; "
            "boundary=frame"
        )
    )


# ============================================================
# STATUS (JSON) — read by esp32_service.py over localhost
# ============================================================

@app.route("/status")
def status():

    return jsonify({
        "current_vehicle_count": current_vehicle_count,
        "stable_vehicle_count": stable_vehicle_count,
        "detection_fps": round(detection_fps, 1),
        "status_text": status_text
    })


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print()
    print("======================================")
    print(" Traffic Control AI")
    print(" Raspberry Pi Vehicle Detection (camera_service)")
    print("======================================")
    print()

    # Camera thread
    threading.Thread(
        target=capture_loop,
        daemon=True
    ).start()


    # YOLO thread
    threading.Thread(
        target=detection_loop,
        daemon=True
    ).start()


    try:

        print("[INFO] Flask server starting...")
        print("[INFO] Open:")
        print("       http://<RASPBERRY_PI_IP>:5000")
        print()

        app.run(
            host="0.0.0.0",
            port=5000,
            debug=False,
            threaded=True,
            use_reloader=False
        )


    except KeyboardInterrupt:

        print("\n[INFO] Stopping...")


    finally:

        running = False

        time.sleep(0.5)

        camera.release()

        print("[INFO] Camera released.")
        print("[INFO] Program stopped.")
