"""AURA Phase 2 - Groq-backed chat assistant.

Two jobs:
  1. detect_intent() - cheap keyword check: is this message a scheduling
     request, or just conversation?
  2. extract_task_details() / chat_reply() - the actual Groq calls.

Callers (app.py) treat any exception from here as "AI unavailable" and
fall back to a friendly in-chat message - never a 500.
"""

import json
import os

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

SCHEDULE_KEYWORDS = (
    "schedule", "remind", "reminder", "task", "appointment", "meeting", "book",
)

_client = None


def _get_client():
    global _client
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key or api_key == "your_groq_api_key_here":
        raise RuntimeError("GROQ_API_KEY is not set. Add it to your .env file.")
    if _client is None:
        _client = Groq(api_key=api_key)
    return _client


def _model():
    return os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")


def detect_intent(message):
    """Return "schedule" if the message looks like a scheduling request,
    else "chat". Pure keyword check - no AI call, so it's instant and free."""
    lowered = (message or "").lower()
    for keyword in SCHEDULE_KEYWORDS:
        if keyword in lowered:
            return "schedule"
    return "chat"


EXTRACTION_SYSTEM_PROMPT = """You extract task/reminder details from a user's message.
Today's date is {today}. Reply with ONLY a JSON object, no other text, shaped like:
{{"title": "short task title", "person_name": "name mentioned or null", "date": "YYYY-MM-DD or null", "time": "HH:MM (24h) or null", "description": "short extra detail or null"}}
Resolve relative dates ("today", "tomorrow", "next monday") into absolute YYYY-MM-DD using today's date above.
If a field cannot be determined, use null for it. Never invent a person_name that wasn't mentioned."""


def extract_task_details(message, today_str):
    """Ask Groq to pull structured task fields out of a free-text message.
    Returns a dict on success, or None if extraction failed/was unusable."""
    client = _get_client()
    try:
        completion = client.chat.completions.create(
            model=_model(),
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT.format(today=today_str)},
                {"role": "user", "content": message},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=300,
        )
        raw = completion.choices[0].message.content
        data = json.loads(raw)
    except Exception:
        return None

    if not isinstance(data, dict) or not data.get("title"):
        return None

    return {
        "title": data.get("title") or "",
        "person_name": data.get("person_name") or "",
        "date": data.get("date") or "",
        "time": data.get("time") or "",
        "description": data.get("description") or "",
    }


CHAT_SYSTEM_PROMPT = """You are AURA, a friendly personal assistant inside a task/reminder app
for Students, Adults, and Elderly users. Keep replies short (1-3 sentences) and warm.
You cannot create tasks yourself in plain conversation - if the user wants something scheduled,
tell them to mention a date/time and you'll prepare a confirmation card for them to approve."""


def chat_reply(message, history=None):
    """Plain conversational reply for non-scheduling messages."""
    client = _get_client()
    messages = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
    for turn in (history or [])[-6:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        content = turn.get("content")
        if content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    completion = client.chat.completions.create(
        model=_model(),
        messages=messages,
        temperature=0.6,
        max_tokens=200,
    )
    return completion.choices[0].message.content.strip()
