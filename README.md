# AURA – Your Personal AI Companion (Phase 3)

A locally hosted Flask web app for managing Student, Adult, and Elderly
profiles along with their tasks and reminders — with an AI assistant,
**Aura**, plus a computer-vision **Vision** page for obstacle-detection
simulation and face registration/recognition. All profile/task/face data
is stored in local JSON files (+ small image samples for faces), no
external database required.

## Features

- **Profiles & tasks** — Student, Adult, and Elderly profiles with tasks,
  reminders, and a per-profile activity log.
- **Aura, the AI assistant** (`/assistant`) — a full-page chat, not a popup:
  - Plain conversation and scheduling via [Groq](https://console.groq.com/)
    (free API key required — a confirmation card lets you review/edit any
    task before it's saved, so nothing is scheduled without your approval).
  - **`@name` tagging** — type `@` followed by a profile's name (autocomplete
    included) to instantly pull up that person's upcoming tasks. This is a
    direct JSON lookup, not an AI call, so it's instant and can't hallucinate
    task details.
  - **"What's on my schedule today?"** — ask about today's tasks or your
    reminders directly (also a plain JSON lookup, not an AI call) without
    needing to `@mention` anyone.
  - **Voice input** — click the mic button and talk; speech is transcribed
    locally with [OpenAI Whisper](https://github.com/openai/whisper) (no
    cloud STT, no `ffmpeg` dependency — audio is decoded with Python's
    stdlib `wave` module).
  - **Voice output** — Aura can speak its replies aloud using the browser's
    built-in Web Speech API (toggle with the speaker icon).
  - **Compact camera widget** — a small camera icon opens an inline panel to
    register a face or turn on recognition right from the chat; a recognized
    face is greeted by name and its pending tasks are read out as a normal
    Aura message.
- **Vision page** (`/vision`) — big-screen camera features, one shared
  webcam, only one mode active at a time:
  - **Simulation** — `sim3u.py`'s YOLOv8 obstacle-distance overlay, streamed
    into the browser (MJPEG) instead of a native window.
  - **Register Face** — capture ~20 samples of a face over a few seconds and
    save it under a name, optionally linked to an existing profile.
  - **Recognize** — turns the camera on and greets anyone registered when
    seen, showing their pending tasks in a big greeting card.
  - **Fullscreen toggle** — expand any of the three streams to the whole
    screen and back with one button.
  - Face identity uses OpenCV's classical **LBPH** recognizer (trained from
    the captured samples) with a Haar-cascade detector — lightweight and
    fully offline, not a deep-learning model. `CONFIDENCE_THRESHOLD` in
    `services/face_service.py` is the knob to tune if matches feel too
    strict or too loose for your camera/lighting.

## Setup (Windows)

1. Open a terminal in the `aura` project folder.
2. Create the virtual environment (inside the project folder):
   ```
   python -m venv venv
   ```
3. Activate it:
   ```
   venv\Scripts\activate
   ```
4. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
   Note: `openai-whisper` pulls in `torch`, and `ultralytics`/
   `opencv-contrib-python` (for the Vision page) pull in `torchvision` and
   OpenCV - altogether a sizeable download (a few hundred MB+) and a local
   speech-to-text model. The YOLOv8n weights (`yolov8n.pt`) are already
   included in the repo, so no extra download is needed for Simulation.
   A webcam is required for the Vision page and the Aura chat page's
   camera widget - the rest of the app works fine without one.
5. Copy `.env.example` to `.env` and add your own Groq API key:
   ```
   copy .env.example .env
   ```
   Get a free key at https://console.groq.com/keys. Without it, scheduling
   and plain chat fall back to a friendly error message, but `@name`
   lookups and the rest of the app still work.
6. Run the app:
   ```
   python app.py
   ```
7. Open your browser at: http://127.0.0.1:5000

### Or just double-click `run.bat`

`run.bat` will create the venv if missing, activate it, install
requirements, and start the app automatically.

## Project Structure

```
aura/
├── venv/                   # virtual environment (not committed)
├── app.py                  # Flask routes / backend logic
├── requirements.txt
├── run.bat
├── sim3u.py                 # standalone YOLOv8 obstacle-detection prototype (CLI)
├── yolov8n.pt               # YOLOv8n weights used by sim3u.py / simulation_service.py
├── services/
│   ├── json_database.py     # tiny JSON-file storage layer
│   ├── ai_service.py        # Groq-backed chat/scheduling
│   ├── voice_service.py     # local Whisper speech-to-text
│   ├── camera_service.py    # shared webcam + mode manager (one camera, one mode at a time)
│   ├── simulation_service.py# per-frame obstacle-distance overlay (reuses sim3u.py helpers)
│   └── face_service.py      # Haar-cascade detection + LBPH face recognition
├── data/                   # auto-created JSON data + face sample images (gitignored)
├── templates/               # Jinja2 HTML templates
│   ├── assistant.html      # the full-page Aura chat (+ compact camera widget)
│   └── vision.html         # Simulation / Register / Recognize big-screen page
└── static/
    ├── css/style.css
    └── js/
        ├── main.js
        ├── assistant.js     # chat, @mention autocomplete, mic, TTS, compact camera widget
        └── vision.js        # Vision page: streaming, fullscreen toggle, recognize polling
```

## Notes

- `data/` and its JSON files (including `faces.json` and the
  `face_samples/` crop images) are created automatically on first run, and
  are gitignored since they hold real profile/task/face data.
- Data persists across restarts — it's just plain JSON (and small images)
  on disk.
- `GROQ_API_KEY` and any other secrets belong in `.env` only — never commit
  that file (it's already gitignored). `.env.example` should only ever
  contain placeholder values.
- The camera is a single shared resource: starting Simulation, Register,
  or Recognize from either the Vision page or Aura's compact widget stops
  whatever else was running first, and opening the webcam can take a while
  (10-25s) the first time after the app starts, depending on your camera
  driver.
