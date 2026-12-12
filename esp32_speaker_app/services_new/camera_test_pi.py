#!/usr/bin/env python3
"""
Raspberry Pi USB camera tester - standalone, no AURA app needed.

  python3 camera_test_pi.py --test          quick check in the terminal (about 10 seconds)
  python3 camera_test_pi.py                 live preview in your browser:  http://<pi-ip>:5001
  python3 camera_test_pi.py --yolo          live preview with YOLO object boxes
  python3 camera_test_pi.py --faces         live preview with face boxes

Options:
  --index N        camera number (default: first camera that works). See the device list in --test.
  --width / --height   picture size (default 640x480)
  --left-half      stereo camera that sends both eyes side by side: use the left eye only
  --model FILE     YOLO model for --yolo (default yolov8n.pt)
  --port N         web port for the live preview (default 5001)

Setup (once):
  sudo apt install -y python3-pip
  pip3 install --break-system-packages opencv-python flask numpy
  pip3 install --break-system-packages ultralytics          (only for --yolo)
  sudo usermod -aG video $USER                               (then log out and back in)
"""

import argparse
import glob
import os
import re
import socket
import sys
import threading
import time

import cv2
import numpy as np


# ============================ camera helpers ============================
def open_camera(source, width, height):
    """Open a USB camera the way that works best on a Pi (V4L2 backend + MJPG).
    Returns an opened cv2.VideoCapture, or None."""
    if sys.platform.startswith("linux"):
        cap = cv2.VideoCapture(source, cv2.CAP_V4L2)
    else:
        cap = cv2.VideoCapture(source)

    if not cap.isOpened():
        cap.release()
        return None

    # MJPG lets a USB camera deliver full frame rate over USB 2 (raw YUYV is much slower)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def fourcc_name(cap):
    value = int(cap.get(cv2.CAP_PROP_FOURCC))
    return "".join(chr((value >> (8 * i)) & 0xFF) for i in range(4)).strip() or "?"


def read_frame(cap, tries=5):
    for _ in range(tries):
        ok, frame = cap.read()
        if ok and frame is not None:
            return frame
        time.sleep(0.05)
    return None


def scan_cameras():
    """Every /dev/videoN that can really deliver a picture -> [(index, (w, h))]."""
    found = []
    devices = glob.glob("/dev/video*")
    indexes = sorted(int(m.group(1)) for d in devices if (m := re.search(r"video(\d+)$", d)))
    if not indexes:                                  # not Linux, or no devices listed
        indexes = list(range(4))

    for index in indexes:
        cap = open_camera(index, 640, 480)
        if cap is None:
            continue
        frame = read_frame(cap, tries=8)
        cap.release()
        if frame is not None:
            found.append((index, (frame.shape[1], frame.shape[0])))
    return found


def brightness_stats(frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return float(gray.mean()), float(gray.std())


def looks_side_by_side(frame):
    """True if the picture seems to hold two near-identical views (a stereo camera's left/right eye)."""
    height, width = frame.shape[:2]
    if width / float(height) < 2.2:
        return False
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    half = width // 2
    left = cv2.resize(gray[:, :half], (160, 90)).astype(np.float32)
    right = cv2.resize(gray[:, half:half * 2], (160, 90)).astype(np.float32)
    left -= left.mean()
    right -= right.mean()
    denominator = float(np.sqrt((left ** 2).sum() * (right ** 2).sum()))
    if denominator < 1e-6:
        return False
    return float((left * right).sum() / denominator) > 0.6


def crop_left(frame):
    return frame[:, : frame.shape[1] // 2]


def pi_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "<pi-ip>"


# ============================ optional AI overlays ============================
class Overlay:
    """YOLO and/or face boxes drawn on a frame (loaded only when asked for)."""

    def __init__(self, use_yolo, use_faces, model_path):
        self.model = None
        self.cascade = None

        if use_yolo:
            from ultralytics import YOLO
            print(f"[INFO] Loading YOLO model {model_path} ...")
            self.model = YOLO(model_path)
        if use_faces:
            self.cascade = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if self.cascade.empty():
                raise RuntimeError("Could not load OpenCV's face detector file.")

    @property
    def active(self):
        return self.model is not None or self.cascade is not None

    def draw(self, frame):
        output = frame
        if self.model is not None:
            result = self.model.predict(frame, imgsz=320, conf=0.45, device="cpu", verbose=False)[0]
            output = result.plot()
        if self.cascade is not None:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            scale = min(1.0, 400.0 / frame.shape[1])
            small = cv2.resize(gray, None, fx=scale, fy=scale) if scale < 1.0 else gray
            for (x, y, w, h) in self.cascade.detectMultiScale(small, 1.1, 4, minSize=(30, 30)):
                x, y, w, h = int(x / scale), int(y / scale), int(w / scale), int(h / scale)
                cv2.rectangle(output, (x, y), (x + w, y + h), (0, 255, 0), 2)
                cv2.putText(output, "face", (x, max(15, y - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        return output


# ============================ terminal test ============================
def run_test(args):
    print("\nRASPBERRY PI CAMERA TEST\n")

    print("1) Looking for cameras...")
    cameras = scan_cameras()
    if not cameras:
        print("   No working camera found.")
        print("   - Is the USB camera plugged in?   (run:  lsusb   and   ls /dev/video*)")
        print("   - Do you have permission?         (run:  sudo usermod -aG video $USER, then log out/in)")
        print("   - Is another program using it?    (close the AURA app / any other camera script)")
        return 1
    for index, (w, h) in cameras:
        print(f"   camera {index}: gives {w}x{h}")

    index = args.index if args.index is not None else cameras[0][0]
    print(f"\n2) Opening camera {index} at {args.width}x{args.height} ...")
    cap = open_camera(index, args.width, args.height)
    if cap is None:
        print("   Could not open it.")
        return 1

    for _ in range(8):                               # let auto-exposure settle
        read_frame(cap)

    print("3) Measuring speed (40 frames)...")
    frame = None
    good = bad = 0
    start = time.time()
    for _ in range(40):
        ok, f = cap.read()
        if ok and f is not None:
            frame = f
            good += 1
        else:
            bad += 1
    elapsed = max(time.time() - start, 1e-6)
    fps = good / elapsed
    fourcc = fourcc_name(cap)
    cap.release()

    if frame is None:
        print("   The camera opened but gave no pictures.")
        return 1

    height, width = frame.shape[:2]
    mean, std = brightness_stats(frame)
    stereo = looks_side_by_side(frame)

    print(f"\n   picture size : {width}x{height}  (asked for {args.width}x{args.height})")
    print(f"   format       : {fourcc}")
    print(f"   speed        : {fps:.1f} frames per second   ({bad} failed reads)")
    print(f"   brightness   : {mean:.0f} / 255   contrast {std:.0f}")

    snapshot = os.path.abspath("camera_test_snapshot.jpg")
    cv2.imwrite(snapshot, frame)
    print(f"   snapshot     : saved to {snapshot}")

    if args.yolo or args.faces:
        print("\n4) Checking the AI overlay...")
        overlay = Overlay(args.yolo, args.faces, args.model)
        test_frame = crop_left(frame) if args.left_half else frame
        t0 = time.time()
        overlay.draw(test_frame.copy())
        print(f"   one frame took {time.time() - t0:.2f} s")

    print("\nRESULT")
    problems = 0
    if fourcc != "MJPG":
        print("  WARN  The camera is not using MJPG, so it may be slow. Try a lower --width/--height.")
        problems += 1
    if fps < 8:
        print("  WARN  Low speed. Use a USB 3 (blue) port if you have a good camera, "
              "or a smaller picture size.")
        problems += 1
    if bad > 5:
        print("  WARN  Many failed reads: check the USB cable and power (use a good 5V 3A supply).")
        problems += 1
    if mean < 40:
        print("  WARN  Picture is very dark: more light, or the lens cap / cover is on.")
        problems += 1
    elif mean > 215:
        print("  WARN  Picture is very bright / washed out: reduce light.")
        problems += 1
    if std < 8:
        print("  WARN  Almost no detail in the picture: the lens may be blocked.")
        problems += 1
    if stereo and not args.left_half:
        print("  NOTE  This looks like a stereo camera sending both eyes side by side.")
        print("        Run with --left-half (and set AURA_STEREO_LEFT_ONLY=1 in the AURA app)")
        print("        so YOLO does not see every vehicle twice.")
    if problems == 0:
        print("  PASS  Camera looks good.")
    return 0


# ============================ live web preview ============================
class Live:
    def __init__(self, args):
        self.args = args
        self.cap = None
        self.running = True
        self.lock = threading.Lock()
        self.raw = None
        self.jpeg = None
        self.capture_fps = 0.0
        self.process_fps = 0.0
        self.status = "starting..."
        self.overlay = Overlay(args.yolo, args.faces, args.model)

    def capture_loop(self):
        index = self.args.index
        fps_count, fps_start = 0, time.time()

        while self.running:
            if self.cap is None or not self.cap.isOpened():
                if index is None:
                    cams = scan_cameras()
                    index = cams[0][0] if cams else None
                if index is None:
                    self.status = "no camera found - retrying..."
                    time.sleep(2)
                    continue
                self.status = f"opening camera {index}..."
                self.cap = open_camera(index, self.args.width, self.args.height)
                if self.cap is None:
                    self.status = f"camera {index} would not open - retrying..."
                    time.sleep(2)
                    continue

            ok, frame = self.cap.read()
            if not ok or frame is None:
                self.status = "camera not delivering pictures..."
                time.sleep(0.05)
                continue

            if self.args.left_half:
                frame = crop_left(frame)

            with self.lock:
                self.raw = frame

            fps_count += 1
            if time.time() - fps_start >= 1.0:
                self.capture_fps = fps_count / (time.time() - fps_start)
                fps_count, fps_start = 0, time.time()

    def process_loop(self):
        last = time.time()
        while self.running:
            with self.lock:
                frame = None if self.raw is None else self.raw.copy()
            if frame is None:
                time.sleep(0.05)
                continue

            try:
                output = self.overlay.draw(frame) if self.overlay.active else frame
            except Exception as exc:
                output = frame
                self.status = f"overlay error: {exc}"
            else:
                self.status = "live"

            now = time.time()
            self.process_fps = 1.0 / max(now - last, 1e-6)
            last = now

            h, w = output.shape[:2]
            cv2.rectangle(output, (0, 0), (w, 26), (0, 0, 0), -1)
            cv2.putText(
                output,
                f"{w}x{h}  camera {self.capture_fps:.0f} fps  shown {self.process_fps:.0f} fps",
                (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)

            ok, buf = cv2.imencode(".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                with self.lock:
                    self.jpeg = buf.tobytes()

            if not self.overlay.active:
                time.sleep(0.03)             # plain preview: no need to spin faster than ~30 fps

    def stream(self):
        last_sent = None
        while self.running:
            with self.lock:
                data = self.jpeg
            if data is None or data is last_sent:
                time.sleep(0.02)
                continue
            last_sent = data
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + data + b"\r\n")


PAGE = """<!DOCTYPE html>
<html><head><title>Pi camera test</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{background:#111;color:#eee;font-family:Arial,sans-serif;text-align:center;margin:0;padding:16px}
 img{width:95%;max-width:900px;border:2px solid #333;border-radius:8px}
 a{color:#6cf} #s{color:#9f9}
</style></head><body>
<h3>Raspberry Pi camera test</h3>
<img src="/video_feed">
<p>Status: <span id="s">...</span> &nbsp; <a href="/snapshot" download="snapshot.jpg">Download snapshot</a></p>
<script>
 setInterval(()=>fetch('/status').then(r=>r.json()).then(j=>{
   document.getElementById('s').textContent=j.status+' ('+j.camera_fps.toFixed(0)+' fps)'}),1000);
</script></body></html>"""


def run_live(args):
    from flask import Flask, Response, jsonify

    live = Live(args)
    app = Flask(__name__)

    @app.route("/")
    def home():
        return PAGE

    @app.route("/video_feed")
    def video_feed():
        return Response(live.stream(), mimetype="multipart/x-mixed-replace; boundary=frame")

    @app.route("/snapshot")
    def snapshot():
        with live.lock:
            data = live.jpeg
        if data is None:
            return Response("No picture yet", status=503)
        return Response(data, mimetype="image/jpeg")

    @app.route("/status")
    def status():
        return jsonify({"status": live.status, "camera_fps": live.capture_fps})

    threading.Thread(target=live.capture_loop, daemon=True).start()
    threading.Thread(target=live.process_loop, daemon=True).start()

    print(f"\nLive camera preview:  http://{pi_ip()}:{args.port}   (Ctrl+C to stop)\n")
    try:
        app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        live.running = False
        time.sleep(0.3)
        if live.cap is not None:
            live.cap.release()
        print("Camera released.")


# ============================ main ============================
def main():
    parser = argparse.ArgumentParser(description="Raspberry Pi USB camera tester")
    parser.add_argument("--test", action="store_true", help="quick check in the terminal")
    parser.add_argument("--index", type=int, default=None, help="camera number (default: first that works)")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--left-half", action="store_true", help="stereo camera: use the left eye only")
    parser.add_argument("--yolo", action="store_true", help="draw YOLO object boxes")
    parser.add_argument("--faces", action="store_true", help="draw face boxes")
    parser.add_argument("--model", default="yolov8n.pt", help="YOLO model file for --yolo")
    parser.add_argument("--port", type=int, default=5001)
    args = parser.parse_args()

    if args.test:
        sys.exit(run_test(args))
    run_live(args)


if __name__ == "__main__":
    main()
