"""
esp32_service.py — Raspberry Pi traffic-light controller service.

Owns the serial link to the ESP32/Arduino board and drives the 4-road
traffic light using the same protocol as aide.ino:

    Python -> Board:
        "R<n>,<t>\n"   Road n GREEN for t seconds   (n = 1..4)
        "ALL_RED\n"    All roads RED

    Board -> Python:
        "READY\n"            sent once on boot
        "ACK R<n>,<t>\n"     command accepted
        "ERR\n"              bad/out-of-range command

This file is independent from camera_service.py — it does not import
it. It only talks to it over HTTP (GET /status on localhost:5000) to
read the stable vehicle count per road and decide green time. If the
camera service is unreachable, it falls back to MIN_GREEN_TIME so the
lights keep cycling.

Run on the Pi (in its own terminal / systemd unit, after camera_service.py):
    python3 esp32_service.py

Manual override / monitoring API (default port 5001):
    GET  /status            current light state + serial connection status
    POST /green/<road 1-4>  force that road GREEN for MIN_GREEN_TIME seconds
    POST /all_red           force all roads RED (pauses the auto-cycle)
    POST /resume            resumes the automatic round-robin cycle
"""

import threading
import time

from flask import Flask, jsonify

try:
    import serial
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False
    print("[WARN] pyserial not installed. Run: pip install pyserial")

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False
    print("[WARN] requests not installed. Run: pip install requests")


# ============================================================
# SERIAL CONFIG — change to match the Pi's board port
# ============================================================

# Typical Pi values: "/dev/ttyUSB0" or "/dev/ttyACM0"
SERIAL_PORT = "/dev/ttyUSB0"
SERIAL_BAUDRATE = 9600
SERIAL_TIMEOUT = 2  # seconds


# ============================================================
# CAMERA SERVICE LINK
# ============================================================

CAMERA_STATUS_URL = "http://127.0.0.1:5000/status"
CAMERA_TIMEOUT = 1.5  # seconds


# ============================================================
# SMART TIMER FORMULA
# effective_time = MIN_GREEN + (vehicle_count x PER_VEHICLE)
# capped at MAX_GREEN. 0 vehicles / camera offline -> MIN_GREEN.
# ============================================================

MIN_GREEN_TIME = 10    # seconds
MAX_GREEN_TIME = 60    # seconds
PER_VEHICLE_SEC = 2    # extra seconds per detected vehicle

ROADS = [1, 2, 3, 4]


# ============================================================
# FLASK
# ============================================================

app = Flask(__name__)


# ============================================================
# SHARED STATE
# ============================================================

lock = threading.Lock()

serial_status = "Not connected"
active_road = 0
remaining_seconds = 0

auto_cycle_enabled = True

running = True

serial_conn = None


# ============================================================
# SERIAL HELPERS
# ============================================================

def connect_board():
    """Open the serial port to the ESP32/Arduino. Returns serial.Serial or None."""

    global serial_status

    if not SERIAL_AVAILABLE:
        with lock:
            serial_status = "pyserial not installed"
        return None

    try:
        ser = serial.Serial(SERIAL_PORT, SERIAL_BAUDRATE, timeout=SERIAL_TIMEOUT)

        # Give the board time to reset after the port opens
        time.sleep(2)
        ser.reset_input_buffer()

        ready = ser.readline().decode(errors="ignore").strip()

        with lock:
            serial_status = f"Connected on {SERIAL_PORT}"

        print(f"[BOARD] Connected on {SERIAL_PORT} | Handshake: {ready or '(none)'}")
        return ser

    except Exception as e:

        with lock:
            serial_status = f"Offline ({e})"

        print(f"[BOARD] Serial failed on {SERIAL_PORT}: {e} — running without hardware")
        return None


def send_green(ser, road_num, seconds):
    """Send R<n>,<t>\\n to the board. Safe no-op if ser is None."""

    if ser is None:
        return

    try:
        ser.write(f"R{road_num},{seconds}\n".encode())
    except Exception as e:
        print(f"[BOARD] Write failed: {e}")


def send_all_red(ser):
    """Send ALL_RED\\n to the board. Safe no-op if ser is None."""

    if ser is None:
        return

    try:
        ser.write(b"ALL_RED\n")
    except Exception as e:
        print(f"[BOARD] Write failed: {e}")


# ============================================================
# CAMERA SERVICE HELPER
# ============================================================

def get_stable_vehicle_count():
    """Read stable_vehicle_count from camera_service.py's /status. 0 on failure."""

    if not REQUESTS_AVAILABLE:
        return 0

    try:
        resp = requests.get(CAMERA_STATUS_URL, timeout=CAMERA_TIMEOUT)
        resp.raise_for_status()
        return int(resp.json().get("stable_vehicle_count", 0))
    except Exception:
        return 0


def calculate_green_time(vehicle_count):

    effective = MIN_GREEN_TIME + (vehicle_count * PER_VEHICLE_SEC)

    return min(effective, MAX_GREEN_TIME)


# ============================================================
# AUTO ROUND-ROBIN CONTROLLER THREAD
# ============================================================

def controller_loop():

    global active_road
    global remaining_seconds

    print("[INFO] Controller thread started.")

    road_index = 0

    while running:

        with lock:
            cycling = auto_cycle_enabled

        if not cycling:
            time.sleep(0.2)
            continue

        road_num = ROADS[road_index % len(ROADS)]

        vehicle_count = get_stable_vehicle_count()
        green_seconds = calculate_green_time(vehicle_count)

        send_green(serial_conn, road_num, green_seconds)

        with lock:
            active_road = road_num
            remaining_seconds = green_seconds

        print(f"[CYCLE] Road {road_num} GREEN for {green_seconds}s "
              f"(vehicles={vehicle_count})")

        elapsed = 0

        while elapsed < green_seconds and running:

            with lock:
                if not auto_cycle_enabled:
                    break

            time.sleep(1)
            elapsed += 1

            with lock:
                remaining_seconds = max(0, green_seconds - elapsed)

        road_index += 1


# ============================================================
# MANUAL OVERRIDE / MONITORING API
# ============================================================

@app.route("/status")
def status():

    with lock:
        return jsonify({
            "serial_status": serial_status,
            "active_road": active_road,
            "remaining_seconds": remaining_seconds,
            "auto_cycle_enabled": auto_cycle_enabled
        })


@app.route("/green/<int:road>", methods=["POST"])
def manual_green(road):

    global auto_cycle_enabled, active_road, remaining_seconds

    if road not in ROADS:
        return jsonify({"error": "road must be 1-4"}), 400

    with lock:
        auto_cycle_enabled = False
        active_road = road
        remaining_seconds = MIN_GREEN_TIME

    send_green(serial_conn, road, MIN_GREEN_TIME)

    return jsonify({"ok": True, "road": road, "seconds": MIN_GREEN_TIME})


@app.route("/all_red", methods=["POST"])
def manual_all_red():

    global auto_cycle_enabled, active_road, remaining_seconds

    with lock:
        auto_cycle_enabled = False
        active_road = 0
        remaining_seconds = 0

    send_all_red(serial_conn)

    return jsonify({"ok": True})


@app.route("/resume", methods=["POST"])
def resume_auto_cycle():

    global auto_cycle_enabled

    with lock:
        auto_cycle_enabled = True

    return jsonify({"ok": True})


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print()
    print("======================================")
    print(" Traffic Control AI")
    print(" Raspberry Pi ESP32/Arduino Light Controller (esp32_service)")
    print("======================================")
    print()

    serial_conn = connect_board()

    threading.Thread(
        target=controller_loop,
        daemon=True
    ).start()

    try:

        print("[INFO] Flask API starting on port 5001...")
        print("[INFO] Open:")
        print("       http://<RASPBERRY_PI_IP>:5001/status")
        print()

        app.run(
            host="0.0.0.0",
            port=5001,
            debug=False,
            threaded=True,
            use_reloader=False
        )

    except KeyboardInterrupt:

        print("\n[INFO] Stopping...")

    finally:

        running = False

        time.sleep(0.5)

        send_all_red(serial_conn)

        if serial_conn is not None:
            serial_conn.close()

        print("[INFO] Serial connection closed.")
        print("[INFO] Program stopped.")
