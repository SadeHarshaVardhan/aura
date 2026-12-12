"""
Aura voice assistant - Raspberry Pi version
  ESP32 + INMP441 mic  ->  Raspberry Pi (Vosk speech recognition)  ->  text
  text -> reply -> espeak speech -> ESP32 speaker

The ESP32 firmware is unchanged: flash aura_assistant.ino as before, then plug the
ESP32 into the Pi with a USB cable.

Run:
  python3 aura_assistant_pi.py          listen and reply (Ctrl+C to quit)
  python3 aura_assistant_pi.py --test   mic check: live level meter for 10 s

Setup once (Raspberry Pi OS, 64-bit recommended):
  sudo apt update
  sudo apt install -y espeak-ng libsndfile1 python3-pip python3-numpy python3-scipy
  pip3 install --break-system-packages pyserial soundfile vosk
  sudo usermod -aG dialout $USER        (then log out and back in, so the Pi may use the USB port)

  Vosk model: put the folder "model" (or "vosk-model-small-en-us-0.15") next to this script,
  or let the script download vosk-model-small-en-us-0.15 automatically the first time.
"""

import sys
import os
import json
import time
import shutil
import subprocess
import tempfile
from datetime import datetime
from math import gcd

import numpy as np
import serial
import serial.tools.list_ports
import soundfile as sf
from scipy.signal import resample_poly

# "auto" = the first USB serial device (ESP32 = /dev/ttyUSB0 or /dev/ttyACM0).
# Or fix it yourself, e.g. "/dev/ttyUSB0"
PORT = "auto"
BAUD = 460800
SAMPLE_RATE = 16000
BLOCK = 512
HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FOLDERS = ["model", "vosk-model-small-en-us-0.15"]   # looked for next to this script
MODEL_NAME = "vosk-model-small-en-us-0.15"                 # downloaded if no folder is found
SPEAK_WORDS_PER_MIN = 150

SPK_HEADER = bytes([0xA5, 0x5A])
CMD_HEADER = bytes([0xA5, 0x5B])
MIC_HEADER = bytes([0xA5, 0x5C])
ACK = b"K"
PACKET_BYTES = BLOCK * 2
WINDOW = 4

# Words Vosk sometimes "hears" in background noise
NOISE_WORDS = {"the", "huh", "a", "uh", "um", "hmm", "and", "but", "i"}


# ===================== Serial link =====================
def find_port():
    if PORT != "auto":
        return PORT
    candidates = sorted(p.device for p in serial.tools.list_ports.comports()
                        if "ttyUSB" in p.device or "ttyACM" in p.device)
    return candidates[0] if candidates else None


def connect():
    port = find_port()
    if port is None:
        raise serial.SerialException("no USB serial device found - is the ESP32 plugged in?")
    print(f"Connecting to Aura on {port}...")
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = BAUD
    ser.timeout = 2
    ser.write_timeout = 5
    ser.dtr = False
    ser.rts = False
    ser.open()

    # One clean reset so every run starts from the same state
    ser.rts = True
    time.sleep(0.1)
    ser.rts = False

    deadline = time.time() + 6
    while time.time() < deadline:
        if b"READY" in ser.readline():
            ser.reset_input_buffer()
            print("Aura is ready.")
            return ser

    print("Warning: no READY from ESP32 (is aura_assistant.ino flashed?)")
    ser.reset_input_buffer()
    return ser


def send_cmd(ser, cmd):
    ser.write(CMD_HEADER + cmd)
    ser.flush()


# ===================== Mic =====================
class Mic:
    def __init__(self, ser):
        self.ser = ser
        self.buf = bytearray()

    def start(self):
        self.ser.reset_input_buffer()
        self.buf.clear()
        send_cmd(self.ser, b"M")

    def stop(self):
        send_cmd(self.ser, b"S")
        time.sleep(0.15)
        self.ser.reset_input_buffer()
        self.buf.clear()

    def read_block(self, timeout=2.0):
        """Return one block of 512 int16 samples, or None on timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            idx = self.buf.find(MIC_HEADER)
            if idx >= 0 and len(self.buf) >= idx + 2 + PACKET_BYTES:
                end = idx + 2 + PACKET_BYTES
                block = np.frombuffer(bytes(self.buf[idx + 2:end]), dtype="<i2")
                del self.buf[:end]
                return block
            if idx > 0:
                del self.buf[:idx]
            elif idx < 0 and len(self.buf) > 1:
                del self.buf[:-1]
            self.buf += self.ser.read(self.ser.in_waiting or 1)
        return None


# ===================== Speaker =====================
def synthesize(text, filename):
    """Text -> WAV file using espeak-ng (sudo apt install espeak-ng)."""
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if exe:
        subprocess.run([exe, "-s", str(SPEAK_WORDS_PER_MIN), "-a", "150", "-w", filename, text],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        import pyttsx3                     # fallback if espeak is missing
        engine = pyttsx3.init()
        engine.setProperty("rate", SPEAK_WORDS_PER_MIN)
        engine.save_to_file(text, filename)
        engine.runAndWait()
        engine.stop()

    for _ in range(50):
        if os.path.exists(filename) and os.path.getsize(filename) > 44:
            return
        time.sleep(0.05)
    raise RuntimeError("Text-to-speech produced no audio. Install it with: sudo apt install espeak-ng")


def to_pcm16(audio, rate):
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


def send_audio(ser, audio):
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


def speak(ser, text):
    print("Aura:", text)
    fd, filename = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        synthesize(text, filename)
        audio, rate = sf.read(filename)
        send_audio(ser, to_pcm16(audio, rate))
    finally:
        if os.path.exists(filename):
            os.remove(filename)


# ===================== Replies =====================
def respond(text):
    """Turn what the user said into Aura's reply. Add your own rules here."""
    t = text.lower()
    words = t.split()

    if any(w in words for w in ("hello", "hi", "hey")):
        return "Hello! I am Aura. How can I help you?"
    if "your name" in t:
        return "My name is Aura."
    if "time" in words:
        return "The time is " + datetime.now().strftime("%I:%M %p")
    if "date" in words or "today" in words:
        return "Today is " + datetime.now().strftime("%A, %d %B %Y")
    if "how are you" in t:
        return "I am doing great, thank you!"
    if "thank" in t:
        return "You're welcome!"

    return "You said: " + text


# ===================== Modes =====================
def mic_test(ser):
    mic = Mic(ser)
    print("\nMIC TEST - speak or tap the mic. 10 seconds...\n")
    mic.start()
    got_any = False
    max_peak = 0
    start = time.time()
    try:
        while time.time() - start < 10:
            block = mic.read_block()
            if block is None:
                print("No mic data from ESP32. Is aura_assistant.ino flashed?")
                return
            got_any = True
            peak = int(np.max(np.abs(block)))
            max_peak = max(max_peak, peak)
            bar = "#" * min(50, peak // 300)
            print(f"\r{peak:6d} |{bar:<50}|", end="", flush=True)
    finally:
        mic.stop()

    print("\n")
    if got_any and max_peak < 50:
        print("Data arrives but it's silent: check mic wiring/power (see notes).")
    elif max_peak < 1500:
        print("Mic works but is quiet: lower MIC_SHIFT on the ESP32 (try 13 or 12).")
    elif max_peak >= 32000:
        print("Mic is clipping: raise MIC_SHIFT on the ESP32 (try 15).")
    else:
        print("Mic looks good!")


def assistant(ser):
    try:
        from vosk import Model, KaldiRecognizer, SetLogLevel
    except ImportError:
        print("Vosk is not installed. Run:  pip install vosk")
        return

    SetLogLevel(-1)
    model_dir = next((os.path.join(HERE, f) for f in MODEL_FOLDERS
                      if os.path.isdir(os.path.join(HERE, f))), None)
    if model_dir:
        print(f"Loading speech model from {os.path.basename(model_dir)}...")
        model = Model(model_dir)
    else:
        print(f"Loading speech model '{MODEL_NAME}' (downloads the first time, ~40 MB)...")
        try:
            model = Model(model_name=MODEL_NAME)
        except Exception as e:
            print("Could not download the model:", e)
            print("Download it on another computer from https://alphacephei.com/vosk/models, "
                  "unzip it and copy the folder next to this script as 'model'.")
            return
    rec = KaldiRecognizer(model, SAMPLE_RATE)

    mic = Mic(ser)
    speak(ser, "Hello, I am Aura. I am listening.")
    mic.start()
    print("\nListening... say something. Say 'goodbye' or press Ctrl+C to quit.\n")

    while True:
        block = mic.read_block()
        if block is None:
            print("\n(no mic data - restarting mic)")
            mic.start()
            continue

        if rec.AcceptWaveform(block.tobytes()):
            text = json.loads(rec.Result()).get("text", "").strip()
            print("\r" + " " * 70 + "\r", end="")

            if not text or text in NOISE_WORDS:
                continue

            print("You said:", text)

            # Mic off while Aura talks, so it doesn't hear itself
            mic.stop()
            if "goodbye" in text or "stop listening" in text:
                speak(ser, "Goodbye!")
                break
            speak(ser, respond(text))
            rec.Reset()
            mic.start()
            print("\nListening...\n")
        else:
            partial = json.loads(rec.PartialResult()).get("partial", "")
            if partial:
                print("\r... " + partial[-60:] + " " * 5, end="", flush=True)


def main():
    try:
        ser = connect()
    except serial.SerialException as e:
        print(f"Could not open the ESP32: {e}")
        print("Check the USB cable, close any other program using the port, and make sure you ran:")
        print("  sudo usermod -aG dialout $USER   (then log out and back in)")
        return

    try:
        if "--test" in sys.argv:
            mic_test(ser)
        else:
            assistant(ser)
    except KeyboardInterrupt:
        print("\nAura stopped.")
    finally:
        try:
            send_cmd(ser, b"S")
        except Exception:
            pass
        ser.close()


if __name__ == "__main__":
    main()
