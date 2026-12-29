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
except ImportError:          # python-dotenv not installed: keys must be real env vars
    pass

SCHEDULE_ACTION_PATTERN = re.compile(
    r"\b(?:schedule|book|create|add|set(?: up)?|make)\b", re.IGNORECASE
)
SCHEDULE_ITEM_PATTERN = re.compile(
    r"\b(?:task|reminder|meeting|appointment|event)\b", re.IGNORECASE
)
REMIND_REQUEST_PATTERN = re.compile(
    r"\bremind me\s+(?:to|about|of|on|at|tomorrow|today|next|every)\b",
    re.IGNORECASE,
)
DIRECT_BOOKING_PATTERN = re.compile(
    r"\b(?:schedule|book)\s+(?:a|an|the|my\s+)?[a-z][a-z'-]*\b",
    re.IGNORECASE,
)
ALARM_CREATE_PATTERN = re.compile(
    r"\b(?:set|create|add|make|schedule)\s+(?:a\s+|an\s+)?(?:new\s+)?alarm\b|"
    r"\bwake\s+(?:me|us)(?:\s+up)?\b",
    re.IGNORECASE,
)
ALARM_NEGATION_PATTERN = re.compile(
    r"\b(?:don't|do not|never)\s+(?:set|create|add|make|schedule)\b",
    re.IGNORECASE,
)
REMINDER_CREATE_PATTERN = re.compile(
    r"\b(?:set|create|add|make|schedule)\s+(?:a\s+|an\s+)?(?:new\s+)?reminder\b",
    re.IGNORECASE,
)
ALARM_TIME_PATTERN = re.compile(
    r"(?<!\d)(?P<hour>\d{1,2})(?::(?P<minute>[0-5]\d))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)?(?!\d)",
    re.IGNORECASE,
)
ALARM_DAY_NAMES = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3,
    "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
ASSESSMENT_REQUEST_PATTERN = re.compile(
    r"\b(?:interactive\s+assessment|take\s+(?:a\s+)?quiz|start\s+(?:a\s+)?(?:quiz|assessment)|"
    r"begin\s+(?:a\s+)?(?:quiz|assessment)|quiz\s+me|test\s+me(?:\s+on)?|"
    r"choose\s+(?:a\s+)?quiz|do\s+(?:a\s+)?quiz|let['’]?s\s+(?:do|take)\s+(?:a\s+)?quiz)\b",
    re.IGNORECASE,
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
        from groq import Groq    # lazy import: app still starts if groq isn't installed yet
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
    """Only treat an explicit scheduling request as a scheduling intent."""
    text = message or ""
    if REMIND_REQUEST_PATTERN.search(text):
        return "schedule"
    if SCHEDULE_ACTION_PATTERN.search(text) and SCHEDULE_ITEM_PATTERN.search(text):
        return "schedule"
    if DIRECT_BOOKING_PATTERN.search(text):
        return "schedule"
    return "chat"


def detect_alarm_create_intent(message):
    """Recognize alarm creation before task/reminder scheduling intent."""
    text = message or ""
    return bool(
        ALARM_CREATE_PATTERN.search(text)
        and not ALARM_NEGATION_PATTERN.search(text)
        and not REMINDER_CREATE_PATTERN.search(text)
        and not REMIND_REQUEST_PATTERN.search(text)
    )


def is_alarm_query(message):
    """Recognize requests to inspect saved alarms, not create one."""
    text = re.sub(r"[^a-z0-9' ]", " ", (message or "").lower())
    has_alarm = re.search(r"\balarm(?:s)?\b", text)
    asks_to_view = re.search(r"\b(?:what|which|when|show|list|view|check|see)\b", text)
    first_person = re.search(r"\b(?:my|our)\s+alarms?\b", text)
    return bool(has_alarm and (asks_to_view or first_person)) and not detect_alarm_create_intent(text)


def extract_alarm_details(message):
    """Extract an alarm time, repeat days, and a compact label without an AI call.

    Alarm intent is deliberately parsed separately from task extraction so
    ordinary task dates and recurring alarm weekdays cannot be confused.
    """
    text = (message or "").strip()
    match = ALARM_TIME_PATTERN.search(text)
    if not match:
        return None
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    ampm = (match.group("ampm") or "").lower().replace(".", "")
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = (hour % 12) + (12 if ampm == "pm" else 0)
    elif not 0 <= hour <= 23:
        return None

    lower = text.lower()
    if re.search(r"\bweekdays?\b", lower):
        repeat_days = [0, 1, 2, 3, 4]
    elif re.search(r"\bweekends?\b", lower):
        repeat_days = [5, 6]
    else:
        mentioned_days = [day for name, day in ALARM_DAY_NAMES.items()
                          if re.search(r"\b{}\b".format(re.escape(name)), lower)]
        repeat_days = sorted(set(mentioned_days)) if mentioned_days else list(range(7))

    label_text = text[:match.start()] + " " + text[match.end():]
    label_text = ALARM_CREATE_PATTERN.sub(" ", label_text)
    label_text = re.sub(r"\bwake\s+(?:me|us)(?:\s+up)?\b", " ", label_text, flags=re.I)
    label_text = re.sub(
        r"\b(?:every\s+day|daily|weekdays?|weekends?|monday|mon|tuesday|tue|tues|"
        r"wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun|"
        r"tomorrow|today|morning|evening|night|please|at|for|on|every|called|named|label|to)\b",
        " ", label_text, flags=re.I,
    )
    label_text = re.sub(r"[^a-zA-Z0-9 '\-]", " ", label_text)
    label_text = re.sub(r"\s+", " ", label_text).strip(" -'")
    label = label_text[:80].strip() or "Alarm"
    return {"label": label, "time": "{:02d}:{:02d}".format(hour, minute),
            "repeat_days": repeat_days}


ASSESSMENT_SYSTEM_PROMPT = """Create a short multiple-choice learning assessment.
Return only a JSON object with a `questions` array. Each question must have:
`question` (one clear question), `options` (exactly four short strings),
`answer_index` (integer from 0 through 3), and `explanation` (one short sentence).
Use the requested topic and an accessible general level. Make questions distinct,
factually sound, and unambiguous. Do not include markdown or any text outside JSON."""


def generate_assessment_questions(topic, question_count=5):
    """Generate and validate one-at-a-time assessment questions."""
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("Enter a subject or topic for the assessment.")
    if not isinstance(question_count, int) or not 3 <= question_count <= 10:
        raise ValueError("Choose between 3 and 10 questions.")

    raw = _complete(
        ASSESSMENT_SYSTEM_PROMPT,
        [{"role": "user", "content": "Topic: {}\nQuestion count: {}".format(topic, question_count)}],
        json_mode=True,
        temperature=0.45,
        max_tokens=min(1800, 300 * question_count),
    )
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("Aura couldn't format the assessment. Try again.") from exc

    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list) or len(questions) != question_count:
        raise ValueError("Aura didn't return the requested number of questions. Try again.")
    clean = []
    for item in questions:
        if not isinstance(item, dict):
            raise ValueError("Aura returned an incomplete question. Try again.")
        question = item.get("question")
        options = item.get("options")
        answer_index = item.get("answer_index")
        explanation = item.get("explanation") or ""
        if (not isinstance(question, str) or not question.strip()
                or not isinstance(options, list) or len(options) != 4
                or not all(isinstance(option, str) and option.strip() for option in options)
                or not isinstance(answer_index, int) or not 0 <= answer_index < 4):
            raise ValueError("Aura returned an incomplete question. Try again.")
        clean.append({
            "question": question.strip(),
            "options": [option.strip() for option in options],
            "answer_index": answer_index,
            "explanation": str(explanation).strip(),
        })
    return clean


def detect_assessment_request(message):
    """Return True for explicit requests to enter interactive quiz mode."""
    return bool(ASSESSMENT_REQUEST_PATTERN.search(message or ""))


def extract_assessment_topic(message):
    """Read an optional topic from phrases like 'quiz me on fractions'."""
    match = re.search(r"\b(?:on|about|covering|in)\s+(.+?)\s*[?.!]*$", message or "", re.IGNORECASE)
    if not match:
        return ""
    topic = re.sub(r"\s+please$", "", match.group(1).strip(), flags=re.IGNORECASE)
    return topic[:120]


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


CHAT_SYSTEM_PROMPT = """You are Aura, a warm, thoughtful assistant in a personal task and reminder app.
Have a natural conversation: answer the user's actual question directly, use recent chat history to
understand follow-ups and references, and avoid repeating yourself or sounding like a scripted help desk.
Usually keep replies to a few clear sentences, but give more detail when the user asks for it. If an
important detail is genuinely unclear, ask one focused follow-up question.

Be honest about what you know. You can only look up schedules when the app explicitly supplies that
information; do not invent tasks, profile details, or actions. Do not claim a reminder was saved.
When the user explicitly asks to schedule something, the app will prepare a confirmation card for
approval. If their request lacks a date, time, or person, explain briefly what is still needed.
Mentioning a task, meeting, or reminder in ordinary conversation is not by itself a request to schedule it."""


def chat_reply(message, history=None):
    """Plain conversational reply for non-scheduling messages."""
    prior_turns = history[-10:] if isinstance(history, list) else []
    recent_messages = []
    remaining_chars = 6000
    for turn in reversed(prior_turns):
        if not isinstance(turn, dict) or turn.get("role") not in ("user", "assistant"):
            continue
        content = turn.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        content = content.strip()[-1200:]
        if len(content) > remaining_chars:
            content = content[-remaining_chars:]
        recent_messages.append({"role": turn["role"], "content": content})
        remaining_chars -= len(content)
        if remaining_chars <= 0:
            break
    user_messages = list(reversed(recent_messages))
    user_messages.append({"role": "user", "content": message})

    return _complete(CHAT_SYSTEM_PROMPT, user_messages, temperature=0.7, max_tokens=300).strip()
