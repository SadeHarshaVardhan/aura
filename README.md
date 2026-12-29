# AURA – Your Personal AI Companion (Phase 3)

A locally hosted Flask web app for managing Student, Adult, and Elderly
profiles along with their tasks and reminders — with an AI assistant,
**Aura**, plus a computer-vision **Vision** page for obstacle-detection
simulation and face registration/recognition. All profile/task/face data
is stored in local JSON files (+ small image samples for faces), no
external database required.

## Features

- **Dashboard and navigation** — the home page brings together today's
  schedule, upcoming one-off reminders, recent profile activity, and quick
  links. People and Activity pages provide a combined profile directory and
  cross-profile history.
- **Reminder management** (`/tasks`) — create, edit, complete, and delete
  one-off tasks and weekday-based recurring reminders for a selected profile.
- **Interactive assessments in Aura chat** — choose a profile, topic, and
  3, 5, or 10 questions. Aura asks one multiple-choice question at a time,
  gives feedback after each answer, and records the final score in that
  person's activity history. Open it with the Quiz button or ask “take a
  quiz on fractions.” Question generation uses the configured AI provider.
- **Persistent alarms** (`/alarms`) — create, edit, pause, delete, repeat,
  snooze, and dismiss alarms. Definitions are saved in `data/alarms.json`;
  a server-side checker keeps their due state while Flask is running, even
  when no AURA page is open. Visual alerts and browser speech appear when an
  AURA page is open. Browser notifications require permission. If the Flask
  process is stopped, alarms are checked when it runs again.
- **Chat scheduling stays separated** — explicit alarm requests such as
  “set an alarm for 7:30” open an alarm confirmation card. “Remind me to…”
  and task requests continue through the task confirmation flow. Asking what
  alarms are active reads the alarm store without querying the AI provider.

- **Profiles & tasks** — Student, Adult, and Elderly profiles with tasks,
  reminders, and a per-profile activity log.
- **Daily reminders** (`/tasks`) — one-off tasks still take a date + time,
  but a reminder can also **repeat** on chosen weekdays (or every day), like
  a phone clock alarm — "take medicine every day", "homework on school
  days". Checking one off only marks *today's* occurrence done; it resets
  itself automatically on the next scheduled day. Shows up on the dashboard,
  the profile page, and Aura's schedule lookups alongside one-off tasks.
- **Aura, the AI assistant** (`/assistant`) — a full-page chat, not a popup:
  - Plain conversation and scheduling via **Groq or Google Gemini** —
    switchable with the `AI_PROVIDER` setting in `.env` (see Setup below), no
    code changes needed. Aura uses recent chat context for follow-up questions
    and distinguishes explicit scheduling requests from casual mentions of
    tasks or meetings. A confirmation card lets you review/edit any task
    before it's saved, so nothing is scheduled without your approval.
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
  - **Wake-word voice chat** — turn on **Listen for Aura**, then say “Aura”
    followed by a request. The recognized text goes through the existing chat
    flow. AURA does not save or upload wake-word audio to Flask; the browser's
    speech-recognition service may process it. This works only while the
    assistant page is open in a browser that supports speech recognition.
  - **Voice output** — Aura can speak its replies aloud using the browser's
    built-in Web Speech API (toggle with the speaker icon).
  - **Timed reminders** — while any AURA page is open, a generic alert reports
    that a reminder is due. Its title and person appear in chat only after the
    camera recognizes the matching registered person in that assistant
    session. Recurring reminders trigger once per scheduled day and can be
    marked done from the chat notice. Desktop notifications can be enabled
    from the sidebar bell control.
  - **Compact camera widget** — a small camera icon opens an inline panel to
    register a face or turn on recognition right from the chat; a recognized
    face is greeted in the active conversation. The recognition event no
    longer appends a full schedule dump or a redundant thread-switch message;
    ask Aura for the person's schedule when you need it. A short "Opening
    camera..." animation covers the startup lag instead of a frozen preview.
  - **Persistent, per-person chat threads** — the conversation is saved in
    the browser (`localStorage`), so switching tabs or reloading never loses
    it. When the camera recognizes a different registered person mid-chat,
    Aura opens that person's own thread; the thread switcher dropdown next to
    the camera button lets you jump back to anyone's past conversation or the
    general chat. Recognition keeps the message list compact and does not
    clear and redraw the already active person's conversation.
- **Vision page** (`/vision`) — big-screen camera features, one shared
  webcam, only one mode active at a time:
  - **Simulation** — Aura's YOLOv8 obstacle-distance service with independent
    registered-face recognition, streamed into the browser (MJPEG) instead of
    a native window.
  - **Register Face** — capture ~20 samples of a face over a few seconds and
    save it under a name, optionally linked to an existing profile.
  - **Recognize** — turns the camera on and greets anyone registered when
    seen, showing their pending tasks in a big greeting card.
  - **Fullscreen toggle** — expand any of the three streams to the whole
    screen and back with one button.
  - Every stream shows a brief loading/buffering animation while the camera
    opens, instead of a blank or frozen frame.
  - Face identity uses OpenCV's classical **LBPH** recognizer (trained from
    the captured samples) with a Haar-cascade detector — lightweight and
    fully offline, not a deep-learning model. `CONFIDENCE_THRESHOLD` in
    `services/face_service.py` is the knob to tune if matches feel too
    strict or too loose for your camera/lighting.

## Setup (Windows)

To get the project running on a new laptop, open a terminal (PowerShell or
Command Prompt), `cd` into wherever you want the project to live, and clone
+ install in one go:

```
git clone https://github.com/SadeHarshaVardhan/aura.git
cd aura
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Then open http://127.0.0.1:5000 in your browser. Step by step:

1. **Clone (or copy) the project folder**, then open a terminal inside it.
2. **Create the virtual environment** (inside the project folder):
   ```
   python -m venv venv
   ```
3. **Activate it**:
   ```
   venv\Scripts\activate
   ```
4. **Install dependencies**:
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
5. **Copy `.env.example` to `.env` and fill in your API key(s)**:
   ```
   copy .env.example .env
   ```
   Open `.env` and set:
   - `AI_PROVIDER` — `groq` (default) or `google`, whichever you have a key
     for.
   - `GROQ_API_KEY` — free key at https://console.groq.com/keys (needed when
     `AI_PROVIDER=groq`).
   - `GOOGLE_API_KEY` — free key at https://aistudio.google.com/apikey
     (needed when `AI_PROVIDER=google`).

   You only need the key for whichever provider you pick - the other one can
   stay as the placeholder. Without a working key, scheduling and plain chat
   fall back to a friendly error message, but `@name` lookups and the rest
   of the app still work. Never commit your real keys - `.env` is already
   gitignored for that reason; only put placeholder values in `.env.example`.
6. **Run the app**:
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
├── sim3u.py                 # separate standalone registered-face recognition simulation (CLI)
├── yolov8n.pt               # YOLOv8n weights used by the Aura obstacle simulation services
├── services/
│   ├── json_database.py     # tiny JSON-file storage layer
│   ├── alarm_service.py     # persistent alarm eligibility checks
│   ├── ai_service.py        # chat/scheduling, backed by Groq or Google Gemini (AI_PROVIDER)
│   ├── voice_service.py     # local Whisper speech-to-text
│   ├── camera_service.py    # shared webcam + mode manager (one camera, one mode at a time)
│   ├── simulation_service.py# Reverse-camera obstacle and registered-face simulation
│   └── face_service.py      # Haar-cascade detection + LBPH face recognition
├── data/                   # auto-created JSON data + face sample images (gitignored)
├── templates/               # Jinja2 HTML templates
│   ├── alarms.html          # alarm management
│   ├── people.html          # combined profile directory
│   ├── activity.html        # cross-profile activity history
│   ├── assistant.html      # the full-page Aura chat (+ compact camera widget)
│   └── vision.html         # Simulation / Register / Recognize big-screen page
└── static/
    ├── css/style.css
    └── js/
        ├── main.js
        ├── tasks.js          # Add Task modal: one-time vs. daily-repeat fields
        ├── assistant.js      # chat (persisted per-person threads), @mention autocomplete, mic, TTS, compact camera widget
        ├── wake_voice.js     # toggle-controlled browser wake-word listener
        └── vision.js         # Vision page: streaming, loading overlay, fullscreen toggle, recognize polling
```

## Notes

- `data/` and its JSON files (including `faces.json` and the
  `face_samples/` crop images) are created automatically on first run, and
  are gitignored since they hold real profile/task/face data.
- Data persists across restarts — it's just plain JSON (and small images)
  on disk.
- `GROQ_API_KEY`, `GOOGLE_API_KEY`, and any other secrets belong in `.env`
  only — never commit that file (it's already gitignored). `.env.example`
  should only ever contain placeholder values.
- Aura's chat history is stored in the browser's `localStorage`, keyed per
  recognized person (plus a general thread) - it survives page reloads and
  tab switches regardless of the Flask server's own lifetime, but it's
  local to that one browser/device, not shared or backed up server-side.
- The camera is a single shared resource: starting Simulation, Register,
  or Recognize from either the Vision page or Aura's compact widget stops
  whatever else was running first, and opening the webcam can take a while
  (10-25s) the first time after the app starts, depending on your camera
  driver.
