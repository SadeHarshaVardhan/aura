# AURA – Your Personal AI Companion (Phase 2)

A locally hosted Flask web app for managing Student, Adult, and Elderly
profiles along with their tasks and reminders — now with an AI assistant,
**Aura**. All profile/task data is stored in local JSON files, no external
database required.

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
  - **Voice input** — click the mic button and talk; speech is transcribed
    locally with [OpenAI Whisper](https://github.com/openai/whisper) (no
    cloud STT, no `ffmpeg` dependency — audio is decoded with Python's
    stdlib `wave` module).
  - **Voice output** — Aura can speak its replies aloud using the browser's
    built-in Web Speech API (toggle with the speaker icon).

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
   Note: `openai-whisper` pulls in `torch`, so this is a sizeable download
   (a few hundred MB) and installs a local speech-to-text model.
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
├── services/
│   ├── json_database.py    # tiny JSON-file storage layer
│   ├── ai_service.py       # Groq-backed chat/scheduling
│   └── voice_service.py    # local Whisper speech-to-text
├── data/                   # auto-created JSON data files (gitignored)
├── templates/               # Jinja2 HTML templates
│   └── assistant.html      # the full-page Aura chat
└── static/
    ├── css/style.css
    └── js/
        ├── main.js
        └── assistant.js     # chat, @mention autocomplete, mic, TTS
```

## Notes

- `data/` and its JSON files are created automatically on first run, and
  are gitignored since they hold real profile/task data.
- Data persists across restarts — it's just plain JSON on disk.
- `GROQ_API_KEY` and any other secrets belong in `.env` only — never commit
  that file (it's already gitignored). `.env.example` should only ever
  contain placeholder values.
