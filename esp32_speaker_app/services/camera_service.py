"""AURA Phase 3 - shared webcam manager.

A webcam can only be opened by one cv2.VideoCapture at a time, and the
Simulation / Face Register / Face Recognize features must never run
against the camera concurrently. This module owns the single background
capture thread; callers switch modes instead of opening their own camera.

simulation_service and face_service are imported lazily inside the loop
thread so that importing this module (e.g. at Flask startup) never
requires opencv/ultralytics to already be installed.
"""

import sys
import threading
import time

MODE_OFF = "off"
MODE_SIMULATION = "simulation"
MODE_FACE_REGISTER = "face_register"
MODE_FACE_WATCH = "face_watch"

CAMERA_INDEX = 0
FRAME_WIDTH = 1280
FRAME_HEIGHT = 720
TARGET_FPS = 15
JPEG_QUALITY = 80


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

        # On Windows, the default backend (MSMF) repeatedly resets many webcams -
        # the LED blinks on/off and no frame ever arrives. DirectShow is stable.
        if sys.platform == "win32":
            cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(CAMERA_INDEX)
        if not cap.isOpened():
            cap.release()
            self._error = "Could not open the camera (index {}).".format(CAMERA_INDEX)
            return False

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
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

        from services import face_service, simulation_service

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

            self._latest_raw = frame
            mode = self.mode

            try:
                if mode == MODE_SIMULATION:
                    annotated, _status = simulation_service.process_frame(frame)
                elif mode == MODE_FACE_REGISTER:
                    annotated = face_service.annotate_for_register(frame)
                elif mode == MODE_FACE_WATCH:
                    annotated, result = face_service.process_frame_watch(frame)
                    self._watch_result = result
                else:
                    annotated = frame
            except Exception:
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
