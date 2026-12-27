"""AURA Phase 3 - face registration & recognition.

Detection: OpenCV's bundled Haar cascade (ships with opencv-python, no
download needed) - mediapipe's legacy Solutions API isn't available in
the mediapipe version that installs for this Python version, and its
Tasks-API replacement needs a model downloaded from Google's servers
that wasn't reachable at the documented URL.

Identity: OpenCV's LBPH (Local Binary Patterns Histogram) face
recognizer, from opencv-contrib - an actual trained model (real
per-face "weights": LBP histograms), not a raw-pixel distance. Each
registration saves its captured face crops to disk under
data/face_samples/<face_id>/ so the recognizer can be rebuilt from
scratch whenever a face is added or removed - simpler than keeping a
separately-persisted binary model file in sync with faces.json.

Still a classical (non deep-learning) recognizer - CONFIDENCE_THRESHOLD
is the main thing worth tuning if matches feel too strict/loose for
your camera and lighting.
"""

import os
import time

import cv2
import numpy as np

from .json_database import JsonDatabase

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACES_DB_PATH = os.path.join(BASE_DIR, "data", "faces.json")
SAMPLES_DIR = os.path.join(BASE_DIR, "data", "face_samples")

# Raspberry Pi: the Haar cascade is run on a downscaled copy of the frame (much faster),
# and the box is scaled back up so the saved face crops are still taken at full resolution.
DETECT_WIDTH = 400

FACE_SIZE = (120, 120)
MIN_FACE_SIZE = (80, 80)
CONFIDENCE_THRESHOLD = 75.0  # LBPH distance; lower = better match.
MIN_SAMPLES_TO_REGISTER = 3
MAX_CAPTURE_SAMPLES = 20
TRAINING_REFRESH_INTERVAL_S = 1.0

_cascade = None
_faces_db = None
_recognizer = None
_label_to_face = {}
_trained = False
_training_signature = None
_last_training_check = 0.0


def _get_cascade():
    global _cascade
    if _cascade is None:
        path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        _cascade = cv2.CascadeClassifier(path)
    return _cascade


def _get_db():
    global _faces_db
    if _faces_db is None:
        _faces_db = JsonDatabase(FACES_DB_PATH)
    return _faces_db


def _largest_box(boxes):
    if len(boxes) == 0:
        return None
    return max(boxes, key=lambda b: b[2] * b[3])


def _prep_crop(gray, box):
    x, y, w, h = box
    crop = cv2.resize(gray[y:y + h, x:x + w], FACE_SIZE)
    return cv2.equalizeHist(crop)


def detect_face(frame):
    """Largest face in `frame` -> (box, equalized_gray_crop), or (None, None).
    NOTE: calling detectMultiScale twice with different scaleFactor values
    on the same CascadeClassifier instance hits an assertion bug in this
    opencv-contrib build (cascadedetect.hpp getScaleData) - so this does a
    single call with a moderately loose scaleFactor rather than a
    strict-then-loose retry."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    height, width = gray.shape[:2]
    scale = 1.0
    small = gray
    min_size = MIN_FACE_SIZE
    if width > DETECT_WIDTH:
        scale = DETECT_WIDTH / float(width)
        small = cv2.resize(gray, (DETECT_WIDTH, int(height * scale)))
        min_size = (max(20, int(MIN_FACE_SIZE[0] * scale)), max(20, int(MIN_FACE_SIZE[1] * scale)))

    boxes = _get_cascade().detectMultiScale(small, scaleFactor=1.08, minNeighbors=4, minSize=min_size)
    box = _largest_box(boxes)
    if box is None:
        return None, None

    if scale != 1.0:
        x, y, w, h = box
        box = (int(x / scale), int(y / scale), int(w / scale), int(h / scale))
    return box, _prep_crop(gray, box)


def _sample_dir(face_id):
    return os.path.join(SAMPLES_DIR, face_id)


def _load_training_data():
    images, labels, label_to_face = [], [], {}
    for label, face in enumerate(_get_db().all()):
        folder = _sample_dir(face["id"])
        if not os.path.isdir(folder):
            continue
        loaded_any = False
        for filename in sorted(os.listdir(folder)):
            img = cv2.imread(os.path.join(folder, filename), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            images.append(img)
            labels.append(label)
            loaded_any = True
        if loaded_any:
            label_to_face[label] = face
    return images, labels, label_to_face


def _registration_signature():
    faces = _get_db().all()
    database_stat = os.stat(FACES_DB_PATH)
    sample_files = []
    for face in faces:
        folder = _sample_dir(face["id"])
        if not os.path.isdir(folder):
            entries = ()
        else:
            file_entries = []
            for filename in sorted(os.listdir(folder)):
                path = os.path.join(folder, filename)
                if os.path.isfile(path):
                    file_stat = os.stat(path)
                    file_entries.append((filename, file_stat.st_mtime_ns, file_stat.st_size))
            entries = tuple(file_entries)
        sample_files.append((face["id"], entries))
    return database_stat.st_mtime_ns, database_stat.st_size, tuple(sample_files)


def _ensure_trained():
    global _recognizer, _label_to_face, _trained, _training_signature, _last_training_check
    now = time.monotonic()
    if _trained and now - _last_training_check < TRAINING_REFRESH_INTERVAL_S:
        return
    if not hasattr(cv2, "face"):
        raise RuntimeError(
            "cv2.face is missing. On the Pi install OpenCV with the contrib modules: "
            "pip3 install --break-system-packages opencv-contrib-python"
        )
    signature = _registration_signature()
    _last_training_check = now
    if _trained and signature == _training_signature:
        return

    images, labels, label_to_face = _load_training_data()
    recognizer = None
    if images:
        recognizer = cv2.face.LBPHFaceRecognizer_create()
        recognizer.train(images, np.array(labels))

    _recognizer = recognizer
    _label_to_face = label_to_face
    _training_signature = signature
    _trained = True


def _invalidate():
    global _trained
    _trained = False


def register(name, user_type, user_id, samples):
    """samples: equalized grayscale crops captured over a few frames
    (see detect_face). Saves them to disk and creates a new face
    record; the recognizer retrains lazily on next use."""
    if len(samples) < MIN_SAMPLES_TO_REGISTER:
        return None, "Couldn't get a clear enough look - stay facing the camera and try again."

    record = _get_db().add({
        "name": name,
        "user_type": user_type or "",
        "user_id": user_id or "",
        "sample_count": len(samples),
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
    })

    folder = _sample_dir(record["id"])
    os.makedirs(folder, exist_ok=True)
    for i, crop in enumerate(samples):
        cv2.imwrite(os.path.join(folder, "{:02d}.png".format(i)), crop)

    _invalidate()
    return record, None


def delete(face_id):
    removed = _get_db().delete(face_id)
    if removed:
        folder = _sample_dir(face_id)
        if os.path.isdir(folder):
            for filename in os.listdir(folder):
                os.remove(os.path.join(folder, filename))
            os.rmdir(folder)
        _invalidate()
    return removed


def list_faces():
    return _get_db().all()


def match(crop, confidence_threshold=None):
    """Return a registered-face match under the default or supplied threshold."""
    _ensure_trained()
    if _recognizer is None:
        return None
    label, confidence = _recognizer.predict(crop)
    threshold = CONFIDENCE_THRESHOLD if confidence_threshold is None else confidence_threshold
    if confidence > threshold:
        return None
    face = _label_to_face.get(label)
    if face is None:
        return None
    return {"face": face, "distance": float(confidence)}


def annotate_for_register(frame):
    """Live preview while registering: box around the largest detected
    face, no matching - just feedback that a face is visible."""
    output = frame.copy()
    box, _ = detect_face(frame)
    if box is not None:
        x, y, w, h = box
        cv2.rectangle(output, (x, y), (x + w, y + h), (0, 255, 0), 2)
        cv2.putText(
            output, "Face detected", (x, max(20, y - 10)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2, cv2.LINE_AA,
        )
    else:
        cv2.putText(
            output, "No face detected", (10, 28),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 165, 255), 2, cv2.LINE_AA,
        )
    return output


def process_frame_watch(frame):
    """Returns (annotated_frame, result_or_None). `result` is
    {"face": record, "distance": float}, for the camera thread to
    report through app.py's per-person cooldown."""
    output = frame.copy()
    box, crop = detect_face(frame)
    if box is None:
        return output, None

    x, y, w, h = box
    result = match(crop)
    label = result["face"]["name"] if result else "Unknown"
    color = (0, 255, 0) if result else (0, 165, 255)

    cv2.rectangle(output, (x, y), (x + w, y + h), color, 2)
    cv2.putText(
        output, label, (x, max(20, y - 10)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA,
    )
    return output, result
