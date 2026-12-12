"""AURA Phase 2 - chat assistant, backed by Groq or Google Gemini.

Two jobs:
  1. detect_intent() - cheap keyword check: is this message a scheduling
     request, or just conversation?
  2. extract_task_details() / chat_reply() - the actual AI calls.

Provider is picked at runtime via the AI_PROVIDER env var ("groq" or
"google"); Groq stays the default so existing setups keep working untouched.

Callers (app.py) treat any exception from here as "AI unavailable" and
fall back to a friendly in-chat message - never a 500.
"""

import json
import os

import re

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:          # python-dotenv not installed: keys must be real environment variables
    pass

SCHEDULE_KEYWORDS = (
    "schedule", "remind", "reminder", "task", "appointment", "meeting", "book",
)

_groq_client = None
_google_client = None


def _provider():
    return os.environ.get("AI_PROVIDER", "groq").strip().lower()


def _get_groq_client():
    global _groq_client
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key or api_key == "your_groq_api_key_here":
        raise RuntimeError("GROQ_API_KEY is not set. Add it to your .env file.")
    if _groq_client is None:
        from groq import Groq    # lazy import: the app still starts if groq isn't installed yet
        _groq_client = Groq(api_key=api_key)
    return _groq_client


def _groq_model():
    return os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant")


def _get_google_client():
    global _google_client
    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key or api_key == "your_google_api_key_here":
        raise RuntimeError("GOOGLE_API_KEY is not set. Add it to your .env file.")
    if _google_client is None:
        from google import genai  # lazy import: only needed when this provider is active
        _google_client = genai.Client(api_key=api_key)
    return _google_client


def _google_model():
    return os.environ.get("GOOGLE_MODEL", "gemini-2.5-flash")


def _complete(system_prompt, user_messages, *, json_mode=False, temperature=0.6, max_tokens=200):
    """Run a chat completion against whichever provider AI_PROVIDER selects.

    user_messages is a list of {"role": "user"|"assistant", "content": str}.
    """
    if _provider() == "google":
        return _google_complete(system_prompt, user_messages, json_mode, temperature, max_tokens)
    return _groq_complete(system_prompt, user_messages, json_mode, temperature, max_tokens)


def _groq_complete(system_prompt, user_messages, json_mode, temperature, max_tokens):
    client = _get_groq_client()
    messages = [{"role": "system", "content": system_prompt}] + user_messages
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    model = _groq_model()
    is_qwen = "qwen" in model.lower()
    if is_qwen:
        max_tokens = max(max_tokens, 800)      # Qwen "thinks" first and that counts against the limit

    def _call(extra):
        return client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
            **extra,
        )

    try:
        completion = _call({"reasoning_format": "hidden"} if is_qwen else {})
    except Exception as exc:
        if is_qwen and "reasoning" in str(exc).lower():
            completion = _call({})
        else:
            raise

    text = completion.choices[0].message.content or ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def _google_complete(system_prompt, user_messages, json_mode, temperature, max_tokens):
    from google.genai import types

    client = _get_google_client()
    contents = [
        types.Content(
            role="model" if turn["role"] == "assistant" else "user",
            parts=[types.Part(text=turn["content"])],
        )
        for turn in user_messages
    ]
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=temperature,
        max_output_tokens=max_tokens,
        response_mime_type="application/json" if json_mode else None,
    )
    response = client.models.generate_content(
        model=_google_model(),
        contents=contents,
        config=config,
    )
    return (response.text or "").strip()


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
    """Ask the configured AI provider to pull structured task fields out of a
    free-text message. Returns a dict on success, or None if extraction
    failed/was unusable."""
    try:
        raw = _complete(
            EXTRACTION_SYSTEM_PROMPT.format(today=today_str),
            [{"role": "user", "content": message}],
            json_mode=True,
            temperature=0.2,
            max_tokens=300,
        )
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
    user_messages = []
    for turn in (history or [])[-6:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        content = turn.get("content")
        if content:
            user_messages.append({"role": role, "content": content})
    user_messages.append({"role": "user", "content": message})

    return _complete(CHAT_SYSTEM_PROMPT, user_messages, temperature=0.6, max_tokens=200).strip()
