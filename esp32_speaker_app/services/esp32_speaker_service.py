"""AURA - speak Aura's chat replies out of the ESP32 + speaker.

Reuses the serial protocol and TTS pipeline from aura_assistant.py:
  reply text -> pyttsx3 (SAPI) -> WAV -> resample to 16 kHz PCM16 -> ESP32
  speaker over USB-serial.

Only the speaker half is wired up here (no mic / Vosk) - app.py calls
speak_async() for a chat reply only when the browser's speaker toggle is
on. The serial port is opened lazily on first use and kept open; any
failure (ESP32 not plugged in, wrong COM port, etc.) is logged and
swallowed so the rest of the Flask app keeps working without it.
"""

import os
import tempfile
import threading
import time
from math import gcd

PORT = os.environ.get("AURA_ESP32_PORT", "COM9")
BAUD = int(os.environ.get("AURA_ESP32_BAUD", "460800"))
SAMPLE_RATE = 16000
BLOCK = 512
SPK_HEADER = bytes([0xA5, 0x5A])
WINDOW = 4

_lock = threading.Lock()
_ser = None


def _connect():
    """Open (or reuse) the serial connection to the ESP32. Raises on failure."""
    global _ser
    if _ser is not None and _ser.is_open:
        return _ser

    import serial

    ser = serial.Serial()
    ser.port = PORT
    ser.baudrate = BAUD
    ser.timeout = 2
    ser.write_timeout = 5
    ser.dtr = False
    ser.rts = False
    ser.open()

    ser.rts = True
    time.sleep(0.1)
    ser.rts = False

    deadline = time.time() + 6
    ready = False
    while time.time() < deadline:
        if b"READY" in ser.readline():
            ready = True
            break
    ser.reset_input_buffer()
    if not ready:
        print("AURA ESP32 speaker: no READY from {} (is it plugged in and flashed?)".format(PORT))

    _ser = ser
    return _ser


def _synthesize(text, filename):
    import pyttsx3

    engine = pyttsx3.init()
    engine.setProperty("rate", 150)
    engine.setProperty("volume", 1.0)
    engine.save_to_file(text, filename)
    engine.runAndWait()
    engine.stop()
    del engine

    for _ in range(50):
        if os.path.exists(filename) and os.path.getsize(filename) > 44:
            return
        time.sleep(0.05)
    raise RuntimeError("TTS did not produce any audio")


def _to_pcm16(audio, rate):
    import numpy as np
    from scipy.signal import resample_poly

    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    if rate != SAMPLE_RATE:
        common = gcd(rate, SAMPLE_RATE)
        audio = resample_poly(audio, SAMPLE_RATE // common, rate // common)
    audio = np.clip(audio, -1.0, 1.0)
    audio = (audio * 32767).astype("<i2")
    padding = (-len(audio)) % BLOCK
    if padding:
        audio = np.pad(audio, (0, padding))
    return audio


def _send_audio(ser, audio):
    ser.reset_input_buffer()
    in_flight = 0
    for i in range(0, len(audio), BLOCK):
        while in_flight >= WINDOW:
            ser.read(1)
            in_flight -= 1
        ser.write(SPK_HEADER + audio[i:i + BLOCK].tobytes())
        in_flight += 1
    while in_flight > 0:
        ser.read(1)
        in_flight -= 1
    time.sleep(0.1)


def speak(text):
    """Synthesize `text` and push it out of the ESP32 speaker. Blocking -
    call via speak_async() from a Flask request handler."""
    if not text:
        return

    fd, filename = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        import soundfile as sf

        with _lock:
            ser = _connect()
            _synthesize(text, filename)
            audio, rate = sf.read(filename)
            _send_audio(ser, _to_pcm16(audio, rate))
    except Exception as e:
        print("AURA ESP32 speaker: could not speak reply ({})".format(e))
    finally:
        if os.path.exists(filename):
            os.remove(filename)


def speak_async(text):
    """Fire-and-forget speak() on a background thread so the HTTP request
    that triggered it (e.g. /chat) doesn't wait on serial I/O + TTS."""
    threading.Thread(target=speak, args=(text,), daemon=True).start()
