# AURA Voice Pipeline — Threading & ESP32 Hardware Notes

Scope: (1) why server-side TTS hits thread errors and how to structure around it,
(2) how to wire an ESP32 + INMP441 mic + speaker without the mic/speaker fighting
over the CPU, network, or each other's audio.

---

## 1. Why TTS "threading issues" happen at all

Your current app (`static/js/assistant.js`) uses the **browser's** `speechSynthesis` —
that runs in the browser's own process, not yours, so Python threading never enters
the picture. The threading problem shows up the moment you move TTS *into* Python
(e.g. `pyttsx3`, `pyaudio` playback, or anything that touches an OS audio driver
from a request handler). Root causes, in order of how often they actually bite:

1. **`pyttsx3` is not thread-safe and not re-entrant.**
   On Windows it wraps SAPI5 via COM. COM objects are bound to the thread that
   created them (`CoInitialize`). Flask's dev server (`app.run(threaded=True)`,
   which is the default) spins up a **new thread per request**. If you call
   `pyttsx3.init()` inside a request handler, each request creates a brand-new
   engine on a brand-new thread — this is what produces `RuntimeError: run loop
   already started` or the engine just silently never speaking on the 2nd call.

2. **`engine.runAndWait()` is blocking and stateful.**
   It drives an internal event loop. Calling it again from another thread while
   one is still "warm" corrupts engine state. Creating a *global* engine object
   and sharing it across request threads without a lock is the single most common
   mistake.

3. **The Flask request thread is the wrong place for audio I/O.**
   Audio playback should not happen on the thread that's also responsible for
   answering HTTP requests — a slow/blocked audio driver call stalls that worker,
   and under `threaded=True` you can get N engines fighting for one audio device.

### The fix pattern (do this instead of ad-hoc threading)

**Simplest and most robust: don't do server-side TTS at all if you can avoid it.**
Client-side `speechSynthesis` (what you already have) has zero threading exposure
server-side. Keep it unless you have a hardware reason to need audio *out of the
server/device itself* (which you do, once ESP32 enters the picture — see §2).

If you must do TTS in Python (e.g. to produce an audio file / stream to ESP32):

- **One dedicated worker thread, one engine, one queue.** Never call
  `pyttsx3.init()` per request.
  ```python
  import threading, queue

  _tts_queue = queue.Queue()

  def _tts_worker():
      import pyttsx3
      engine = pyttsx3.init()          # created once, on this thread only
      while True:
          text, done_evt = _tts_queue.get()
          engine.say(text)
          engine.runAndWait()
          done_evt.set()

  threading.Thread(target=_tts_worker, daemon=True).start()

  def speak(text):
      done = threading.Event()
      _tts_queue.put((text, done))
      done.wait()                      # or return immediately if fire-and-forget
  ```
  This gives you a single-producer/single-consumer pattern — no engine is ever
  touched by two threads at once, and Flask's request threads only ever *enqueue*.

- **Or: isolate TTS in a subprocess**, not a thread. `pyttsx3` → generate a WAV
  file via a short-lived subprocess call, then stream the file. Processes don't
  share COM/engine state, so this sidesteps the thread-safety problem entirely at
  the cost of a little latency. Good option if TTS requests are infrequent.

- **Or: use a cloud/HTTP TTS API** (you already have a Groq key in `.env` —
  Groq's TTS endpoint, or any REST TTS) instead of a local engine. An HTTP call is
  naturally thread-safe; you're just making a network request from the Flask
  thread. This is the lowest-effort fix if `pyttsx3` is the specific thing that
  broke.

**Where to focus first:** identify exactly which call is shared mutable state
(almost always the `engine` object). Fix *that* before touching anything else —
most "threading issues" in TTS code are one un-synchronized global object, not a
deep architectural problem.

---

## 2. Adding ESP32 + INMP441 (mic) + speaker (amp/DAC)

This is a genuinely different environment: no OS, no GIL, no Flask threads —
**FreeRTOS tasks** on a dual-core chip. The concepts rhyme with Python threading
(shared state needs protection) but the primitives are different (tasks, queues,
semaphores, not `threading.Thread`/`Lock`).

### 2.1 Hardware-level facts that drive the design

- **INMP441** is an I2S *digital* mic (not analog, no ADC needed) — 24-bit
  samples delivered over I2S, typically clocked at 16kHz or 44.1kHz for your use
  case use **16kHz, mono** (matches Whisper's native rate — you already resample
  to 16kHz server-side in `voice_service.py`; doing it at 16kHz on-device avoids
  that resampling step entirely).
- **ESP32 has two I2S peripheral instances** (I2S0 and I2S1 on original ESP32;
  check your exact variant). This matters because:
  - Mic input (INMP441, I2S **receive**) and speaker output (I2S **transmit**,
    e.g. to a MAX98357A amp or a PCM5102 DAC) should ideally be on **separate I2S
    peripherals**, not time-shared on one. Trying to multiplex RX/TX on a single
    I2S bus works but adds complexity and risk of underrun/overrun.
- **Full-duplex (listen while speaking) causes acoustic feedback** — the mic
  will pick up the speaker's own output. For a push-to-talk or "listen, then
  speak" assistant (which is what your current app does — mic button toggles
  recording, separate from TTS output), you don't need true full-duplex. Simplest
  and most reliable: **mute/disable the mic task while the speaker task is
  playing** (state machine: IDLE → LISTENING → THINKING → SPEAKING → IDLE).
  Only invest in echo cancellation (AEC) if you need barge-in/interrupt support.

### 2.2 Task layout (this is "where to focus")

Structure it as **4 FreeRTOS tasks + 1 shared state machine**, not one big loop:

| Task | Core (suggestion) | Job | Talks to others via |
|---|---|---|---|
| `mic_capture_task` | Core 1 | Reads I2S DMA buffer from INMP441 in a tight loop, pushes raw PCM chunks | → `FreeRTOS Queue` (audio frames out) |
| `net_task` | Core 0 | Pulls frames from the queue, batches into a WAV, POSTs to `/chat/voice` (or streams), gets reply text/audio back | Queue in, HTTP client, → `tts_queue` |
| `speaker_task` | Core 1 (after mic stops) | Pulls decoded PCM from a queue, writes to I2S TX / amp | ← `tts_queue` |
| `state_task` (or just a shared `enum` + mutex) | either | Owns the IDLE/LISTENING/SPEAKING state, gates whether `mic_capture_task` is actually reading or just dropping samples | Mutex/atomic flag read by both mic and speaker tasks |

Key FreeRTOS-specific pitfalls to design around up front:

- **Use `xQueueSend`/`xQueueReceive` to pass audio buffers between tasks** —
  never a shared global buffer without a mutex. This is the direct analogue of
  your Python threading bug: one un-synchronized shared object breaks everything.
- **Pin WiFi/HTTP work and audio capture to different cores** (`xTaskCreatePinnedToCore`).
  WiFi's internal task runs at a high priority on Core 0 by default; if your mic
  task also lives there and WiFi gets busy, you'll get I2S DMA underruns
  (crackling/dropped audio) because the mic task got starved.
  → **Mic capture on Core 1, networking on Core 0.**
- **Size I2S DMA buffers and task stacks deliberately**, don't use defaults blindly.
  Too-small DMA buffers under a busy WiFi task = audible glitches. Too-small task
  stack = silent heap corruption that's miserable to debug. Start with the
  values from Espressif's I2S example and only shrink after it's working.
- **The watchdog timer (WDT) will reset your board** if any task blocks too long
  without yielding (e.g. a tight loop with no `vTaskDelay`/`taskYIELD`). If
  recording "randomly reboots," check for a busy-loop in your capture or network
  task first.
- **Use PSRAM for audio buffers** if your board has it and you're buffering more
  than ~1-2 seconds of audio — ESP32 internal RAM is small (~300KB usable) and
  fragments easily; recording buffers are the first thing to blow it.
- **Give the amp (e.g. MAX98357A `SD` pin) an explicit enable/disable GPIO** tied
  to the SPEAKING state, so it's physically muted (not just silent PCM) outside
  that state — cuts hiss/pop and halves your feedback risk for free.

### 2.3 Where this plugs into your existing Flask backend

Your `/chat/voice` endpoint already accepts a WAV blob and returns transcribed
text (`services/voice_service.py`). The ESP32 side can reuse that **exact**
endpoint unchanged — the `net_task` just needs to:
1. Record 16kHz/16-bit mono PCM (match what `_wav_bytes_to_float32` expects — you
   already handle sample-width/rate mismatches server-side, but matching on-device
   avoids wasted bandwidth and resampling latency).
2. Wrap it in a minimal 44-byte WAV header (same format `encodeWav` in
   `assistant.js` builds — port that logic almost verbatim to C).
3. `POST` as multipart form (`audio` field) to `/chat/voice`.
4. For the reply: either (a) have the server return text and do TTS **on-device**
   (ESP32 has no built-in TTS — you'd need a cloud TTS API call returning audio
   bytes to play), or (b) have the server call a cloud TTS API itself and stream
   back raw PCM/WAV for the `speaker_task` to play. **(b) is simpler** — keeps all
   TTS logic in Python/Flask where you already have the Groq key, and the ESP32
   stays a dumb mic+speaker endpoint.

### 2.4 Priority order if you're doing this solo

1. Get mic → I2S → WAV → WiFi → `/chat/voice` → text response working with
   **no speaker at all** first (just print/log the reply). Prove capture and
   networking independently before adding playback.
2. Add speaker playback as a *separate, isolated* test (play a hardcoded WAV
   file from flash) before wiring it to the TTS response. Prove the I2S TX path
   works in isolation.
3. Only then combine both with the state machine gating mic vs. speaker.
4. Add WiFi-task-starving-audio-task defenses (core pinning, buffer sizing) once
   you can reproduce actual glitches — don't pre-optimize this blind.

---

## 3. Quick triage checklist (keep this handy)

- TTS not speaking / throws on 2nd call → shared engine object across threads,
  not re-entrant. Fix: single worker thread + queue (§1).
- Audio crackles/drops on ESP32 → DMA buffer too small or WiFi task starving
  mic task. Fix: core pinning + buffer sizing (§2.2).
- ESP32 randomly reboots while recording → watchdog timeout from a blocking loop
  with no yield. Fix: add `vTaskDelay` in any tight polling loop.
- Mic picks up the speaker's own voice → no mute gating between listen/speak
  states. Fix: explicit state machine + amp enable pin (§2.1/§2.2).
- Audio sounds right speed/pitch but garbled → sample rate or bit-depth mismatch
  between INMP441 output and what the server WAV parser expects (see
  `_wav_bytes_to_float32` in `services/voice_service.py` for exactly what format
  the server assumes: 16-bit PCM, little-endian, matches `<i2`).
