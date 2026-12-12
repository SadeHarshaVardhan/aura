"""AURA Phase 3 - shared webcam manager.

A webcam can only be opened by one cv2.VideoCapture at a time, and the
Simulation / Face Register / Face Recognize features must never run
against the camera concurrently. This module owns the single background
capture thread; callers switch modes instead of opening their own camera.

simulation_service and face_service are imported lazily inside the loop
thread so that importing this module (e.g. at Flask startup) never
requires opencv/ultralytics to already be installed.
"""

import os
import sys
import threading
import time

MODE_OFF = "off"
MODE_SIMULATION = "simulation"
MODE_FACE_REGISTER = "face_register"
MODE_FACE_WATCH = "face_watch"

# Raspberry Pi friendly defaults. Override with environment variables if needed.
#   AURA_CAMERA_INDEX      0  (or a path like /dev/video0)
#   AURA_STEREO_LEFT_ONLY  1  if your USB stereo camera sends both eyes side by side
_cam = os.environ.get("AURA_CAMERA_INDEX", "0")
CAMERA_INDEX = int(_cam) if _cam.isdigit() else _cam
FRAME_WIDTH = int(os.environ.get("AURA_FRAME_WIDTH", "640"))    # 640x480 keeps YOLO/faces usable on a Pi
FRAME_HEIGHT = int(os.environ.get("AURA_FRAME_HEIGHT", "480"))
TARGET_FPS = 15
JPEG_QUALITY = 75
STEREO_LEFT_ONLY = os.environ.get("AURA_STEREO_LEFT_ONLY", "0") == "1"


class CameraManager:
    """Singleton; use the module-level `manager` instance."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cap = None
        self._thread = None
        self._running = False
        self.mode = MODE_OFF
        self._latest_jpeg = None
        self._latest_raw = None
        self._watch_result = None
        self._error = None

    def switch_mode(self, mode):
        """Stop whatever's active, then start `mode` (or stay off for MODE_OFF).
        Returns (success, error_message)."""
        with self._lock:
            self._stop_locked()
            if mode == MODE_OFF:
                self.mode = MODE_OFF
                return True, None

            self._error = None
            if not self._start_locked():
                self.mode = MODE_OFF
                return False, self._error or "Could not open the camera."

            self.mode = mode
            return True, None

    def stop(self):
        with self._lock:
            self._stop_locked()
            self.mode = MODE_OFF

    def get_mode(self):
        return self.mode

    def get_jpeg(self):
        return self._latest_jpeg

    def get_raw_frame(self):
        """Latest raw BGR frame (for face capture), or None."""
        return self._latest_raw

    def get_watch_result(self):
        """Most recent single-frame face match from MODE_FACE_WATCH, or None."""
        return self._watch_result

    def mjpeg_generator(self, expected_mode):
        """Yields multipart JPEG chunks while `mode` still matches the
        route that opened the stream. A stale <img> just stops updating
        once the mode changes away."""
        boundary = b"--frame"
        delay = 1.0 / TARGET_FPS
        while self.mode == expected_mode:
            frame = self._latest_jpeg
            if frame is not None:
                yield (
                    boundary + b"\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
            time.sleep(delay)

    # ---------- internal ----------

    def _start_locked(self):
        import cv2

        # On Linux/Pi use the V4L2 backend directly: faster to open and more reliable for USB cameras.
        # On Windows, the default backend (MSMF) repeatedly resets many webcams - the LED blinks
        # on/off and no frame ever arrives - so force DirectShow instead.
        if sys.platform.startswith("linux"):
            cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_V4L2)
        elif sys.platform == "win32":
            cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(CAMERA_INDEX)
        if not cap.isOpened():
            cap.release()
            self._error = "Could not open the camera ({}). Check the USB cable and that no other " \
                          "program is using it.".format(CAMERA_INDEX)
            return False

        # MJPG lets a USB camera deliver full frame rate over USB 2 (raw YUYV is much slower)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)         # always the newest frame, no lag
        self._cap = cap
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _stop_locked(self):
        self._running = False
        thread = self._thread
        self._thread = None
        cap = self._cap
        self._cap = None
        if thread is not None:
            thread.join(timeout=2.0)
        if cap is not None:
            cap.release()
        self._latest_jpeg = None
        self._latest_raw = None
        self._watch_result = None

    def _loop(self):
        import cv2

        # Import each service on its own, so a missing package for one (e.g. ultralytics for
        # simulation) doesn't also take down the others or silently kill this thread.
        try:
            from . import face_service
        except Exception as exc:
            face_service = None
            self._error = "Face features unavailable: {}".format(exc)
            print("[camera_service]", self._error)
        try:
            from . import simulation_service
        except Exception as exc:
            simulation_service = None
            self._error = "Simulation unavailable: {}".format(exc)
            print("[camera_service]", self._error)

        delay = 1.0 / TARGET_FPS
        while self._running:
            tick_start = time.time()
            cap = self._cap
            if cap is None:
                break

            ok, frame = cap.read()
            if not ok:
                time.sleep(delay)
                continue

            if STEREO_LEFT_ONLY:
                frame = frame[:, : frame.shape[1] // 2]   # side-by-side stereo: keep the left eye only

            self._latest_raw = frame
            mode = self.mode

            try:
                if mode == MODE_SIMULATION and simulation_service is not None:
                    annotated, _status = simulation_service.process_frame(frame)
                elif mode == MODE_FACE_REGISTER and face_service is not None:
                    annotated = face_service.annotate_for_register(frame)
                elif mode == MODE_FACE_WATCH and face_service is not None:
                    annotated, result = face_service.process_frame_watch(frame)
                    self._watch_result = result
                else:
                    annotated = frame
            except Exception as exc:
                self._error = "Frame processing failed: {}".format(exc)
                annotated = frame

            encoded, buf = cv2.imencode(
                ".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
            )
            if encoded:
                self._latest_jpeg = buf.tobytes()

            elapsed = time.time() - tick_start
            if elapsed < delay:
                time.sleep(delay - elapsed)


manager = CameraManager()
