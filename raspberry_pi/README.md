# Raspberry Pi deployment

Standalone copies of the two services that run directly on the Raspberry Pi,
separate from the main `app.py` / `services/` code on the dev machine.

- `camera_service.py` — USB camera + YOLO vehicle detection, serves the live
  video feed and a `/status` JSON endpoint (port 5000).
- `esp32_service.py` — talks to the ESP32/Arduino traffic-light board over
  serial, reads vehicle counts from `camera_service.py`'s `/status`, and
  decides green-light timing (port 5001).

## Setup on the Pi

```
pip install -r requirements.txt
```

`camera_service.py` needs a YOLO weights file next to it (see `MODEL_PATH`
at the top of the script — update it if your weights file has a different
name, e.g. copy `yolov8n.pt` from the project root here and point
`MODEL_PATH` at it).

## Run (two terminals, or two systemd units)

```
python3 camera_service.py     # start first — exposes /status on :5000
python3 esp32_service.py      # start second — reads /status, drives the board
```

`esp32_service.py` expects the board on `SERIAL_PORT` (default
`/dev/ttyUSB0`) — update that constant if your board shows up elsewhere
(check with `ls /dev/tty*`).

These two files are independent of the rest of the repo (no imports from
`services/` or `app.py`) — this folder can be copied to the Pi on its own.
