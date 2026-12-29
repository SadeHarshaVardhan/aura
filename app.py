"""AURA - Your Personal AI Companion (Phase 1)

Plain Flask backend: user profiles (students/adults/elderly), tasks &
reminders, settings. All data lives in local JSON files under data/.
No AI features in this phase.
"""

import os
import re
import importlib.util
import threading
import time
from datetime import datetime, timedelta

from dotenv import load_dotenv
from flask import Flask, Response, flash, jsonify, redirect, render_template, request, url_for

from services import ai_service, alarm_service, camera_service, face_service, reminder_service, voice_service
from services.json_database import JsonDatabase, JsonSettings

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

app = Flask(__name__)
app.secret_key = "aura-phase1-dev-secret"

db = {
    "student": JsonDatabase(os.path.join(DATA_DIR, "students.json")),
    "adult": JsonDatabase(os.path.join(DATA_DIR, "adults.json")),
    "elderly": JsonDatabase(os.path.join(DATA_DIR, "elderly.json")),
}
tasks_db = JsonDatabase(os.path.join(DATA_DIR, "tasks.json"))
alarms_db = JsonDatabase(os.path.join(DATA_DIR, "alarms.json"))
assessments_db = JsonDatabase(os.path.join(DATA_DIR, "assessments.json"))
settings_db = JsonSettings(
    os.path.join(DATA_DIR, "settings.json"),
    defaults={"owner_name": "Owner", "time_format": "24h", "theme": "dark"},
)

USER_TYPE_LABELS = {"student": "Student", "adult": "Adult", "elderly": "Elderly"}
PAGE_ENDPOINT = {"student": "students_page", "adult": "adults_page", "elderly": "elderly_page"}
WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---------- helpers ----------

def now():
    return datetime.now()


def today_str():
    return now().strftime("%Y-%m-%d")


def validate_age(value):
    try:
        age = int(value)
    except (TypeError, ValueError):
        return None
    return age if 1 <= age <= 120 else None


def validate_phone(value):
    digits = re.sub(r"\D", "", value or "")
    return 7 <= len(digits) <= 15


def split_csv(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def find_user(user_type, user_id):
    if user_type not in db or not user_id:
        return None
    return db[user_type].get(user_id)


def user_display_name(user_type, user_id):
    user = find_user(user_type, user_id)
    return user["name"] if user else "Unknown"


def log_activity(user_type, user_id, event):
    user = find_user(user_type, user_id)
    if not user:
        return
    activity = user.get("activity", [])
    activity.insert(0, {"event": event, "timestamp": now().strftime("%Y-%m-%d %H:%M")})
    db[user_type].update(user_id, {"activity": activity})


def task_datetime(task):
    try:
        return datetime.strptime("{} {}".format(task["date"], task["time"]), "%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return None


def is_recurring(task):
    return bool(task.get("repeat_days"))


def recurring_due_today(task):
    return now().weekday() in (task.get("repeat_days") or [])


def recurring_done_today(task):
    return today_str() in (task.get("completed_dates") or [])


def task_is_pending_now(task):
    """True if this task still needs doing right now - for a recurring
    reminder that's "due today and not done today", for a one-off task
    that's simply "not completed"."""
    if is_recurring(task):
        return recurring_due_today(task) and not recurring_done_today(task)
    return not task.get("completed")


def repeat_label(task):
    days = sorted(task.get("repeat_days") or [])
    if not days:
        return ""
    if days == list(range(7)):
        return "Daily"
    return ", ".join(WEEKDAY_LABELS[d] for d in days)


def task_when_label(task):
    if is_recurring(task):
        return "{} at {}".format(repeat_label(task), task.get("time") or "no time set")
    when = " ".join(part for part in (task.get("date"), task.get("time")) if part)
    return when or "no date/time set"


def attach_recurring_flags(task):
    t = dict(task)
    t["is_recurring"] = is_recurring(t)
    t["due_today"] = recurring_due_today(t)
    t["done_today"] = recurring_done_today(t)
    t["repeat_label"] = repeat_label(t)
    return t


def all_users_grouped():
    return {
        "student": db["student"].all(),
        "adult": db["adult"].all(),
        "elderly": db["elderly"].all(),
    }


def attach_user_name(task):
    t = attach_recurring_flags(task)
    t["user_name"] = user_display_name(t.get("user_type"), t.get("user_id"))
    return t


def attach_linked_name(face):
    f = dict(face)
    f["linked_name"] = (
        user_display_name(face["user_type"], face["user_id"])
        if face.get("user_type") and face.get("user_id")
        else None
    )
    return f


def mention_users_payload():
    """Trimmed {type: [{id, name}]} for the @mention autocomplete script tag -
    avoids embedding full profile records (phone numbers, etc.) in page source."""
    return {
        user_type: [{"id": u["id"], "name": u["name"]} for u in users]
        for user_type, users in all_users_grouped().items()
    }


@app.context_processor
def inject_globals():
    return {
        "settings": settings_db.get_all(),
        "chat_users": all_users_grouped(),
        "mention_users": mention_users_payload(),
    }


# ---------- dashboard ----------

def get_today_and_upcoming(upcoming_limit=5):
    """(todays_tasks, upcoming_reminders) - shared by the dashboard and
    Aura's "what's on my schedule" chat query. todays_tasks mixes one-off
    tasks dated today with recurring reminders due today, like a phone
    clock's "today" alarm list."""
    all_tasks = tasks_db.all()
    today = today_str()
    todays_tasks = sorted(
        [
            attach_user_name(t) for t in all_tasks
            if (not is_recurring(t) and t.get("date") == today and not t.get("completed"))
            or (is_recurring(t) and task_is_pending_now(t))
        ],
        key=lambda t: t.get("time", ""),
    )

    current = now()
    upcoming = []
    for t in all_tasks:
        if is_recurring(t) or t.get("completed"):
            continue
        dt = task_datetime(t)
        if dt and dt >= current:
            upcoming.append((dt, t))
    upcoming.sort(key=lambda pair: pair[0])
    upcoming_reminders = [attach_user_name(t) for _, t in upcoming[:upcoming_limit]]

    return todays_tasks, upcoming_reminders


@app.route("/")
def dashboard():
    users = all_users_grouped()
    counts = {
        "students": len(users["student"]),
        "adults": len(users["adult"]),
        "elderly": len(users["elderly"]),
    }
    counts["total"] = counts["students"] + counts["adults"] + counts["elderly"]

    todays_tasks, upcoming_reminders = get_today_and_upcoming()
    recent_activity = []
    for user_type, grouped_users in users.items():
        for user in grouped_users:
            for event in user.get("activity", []):
                recent_activity.append({
                    "name": user.get("name", "Unknown"),
                    "user_type": user_type,
                    "timestamp": event.get("timestamp", ""),
                    "event": event.get("event", ""),
                })
    recent_activity.sort(key=lambda event: event["timestamp"], reverse=True)
    alarm_count = sum(1 for alarm in alarms_db.all() if alarm.get("enabled", True))
    ai_provider = os.environ.get("AI_PROVIDER", "groq").strip().lower()
    ai_key_name = "GOOGLE_API_KEY" if ai_provider == "google" else "GROQ_API_KEY"
    ai_ready = ai_provider in ("google", "groq") and bool(os.environ.get(ai_key_name))
    voice_ready = importlib.util.find_spec("whisper") is not None

    return render_template(
        "dashboard.html",
        active_page="dashboard",
        counts=counts,
        todays_tasks=todays_tasks,
        upcoming_reminders=upcoming_reminders,
        recent_activity=recent_activity[:6],
        alarm_count=alarm_count,
        camera_mode=camera_service.manager.get_mode(),
        ai_ready=ai_ready,
        ai_provider=ai_provider,
        voice_ready=voice_ready,
    )


# ---------- user sections ----------

def build_user_record(user_type, form):
    name = (form.get("name") or "").strip()
    age = validate_age(form.get("age"))
    errors = []
    if not name:
        errors.append("Name is required.")
    if age is None:
        errors.append("Age must be a number between 1 and 120.")

    record = {"name": name, "age": age}

    if user_type == "student":
        klass = (form.get("class") or "").strip()
        school = (form.get("school") or "").strip()
        if not klass:
            errors.append("Class is required.")
        if not school:
            errors.append("School name is required.")
        record["class"] = klass
        record["school"] = school
        record["subjects"] = split_csv(form.get("subjects"))

    elif user_type == "adult":
        occupation = (form.get("occupation") or "").strip()
        if not occupation:
            errors.append("Occupation is required.")
        record["occupation"] = occupation
        record["interests"] = split_csv(form.get("interests"))

    elif user_type == "elderly":
        emergency_name = (form.get("emergency_name") or "").strip()
        emergency_phone = (form.get("emergency_phone") or "").strip()
        if not emergency_name:
            errors.append("Emergency contact name is required.")
        if not validate_phone(emergency_phone):
            errors.append("Emergency phone number must be 7-15 digits.")
        record["emergency_name"] = emergency_name
        record["emergency_phone"] = emergency_phone

    return record, errors


@app.route("/students")
def students_page():
    return render_template("students.html", active_page="students", users=db["student"].all())


@app.route("/adults")
def adults_page():
    return render_template("adults.html", active_page="adults", users=db["adult"].all())


@app.route("/elderly")
def elderly_page():
    return render_template("elderly.html", active_page="elderly", users=db["elderly"].all())


@app.route("/users/<user_type>/add", methods=["POST"])
def add_user(user_type):
    if user_type not in db:
        flash("Unknown user type.", "error")
        return redirect(url_for("dashboard"))

    record, errors = build_user_record(user_type, request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for(PAGE_ENDPOINT[user_type]))

    record["activity"] = []
    created = db[user_type].add(record)
    log_activity(user_type, created["id"], "Profile created")
    flash("{} '{}' added successfully.".format(USER_TYPE_LABELS[user_type], created["name"]), "success")
    return redirect(url_for(PAGE_ENDPOINT[user_type]))


@app.route("/users/<user_type>/edit/<user_id>", methods=["POST"])
def edit_user(user_type, user_id):
    if user_type not in db or not find_user(user_type, user_id):
        flash("User not found.", "error")
        return redirect(url_for("dashboard"))

    record, errors = build_user_record(user_type, request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for(PAGE_ENDPOINT[user_type]))

    db[user_type].update(user_id, record)
    log_activity(user_type, user_id, "Profile updated")
    flash("{} '{}' updated successfully.".format(USER_TYPE_LABELS[user_type], record["name"]), "success")
    return redirect(url_for(PAGE_ENDPOINT[user_type]))


@app.route("/users/<user_type>/delete/<user_id>", methods=["POST"])
def delete_user(user_type, user_id):
    if user_type not in db:
        flash("Unknown user type.", "error")
        return redirect(url_for("dashboard"))

    user = find_user(user_type, user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for(PAGE_ENDPOINT[user_type]))

    db[user_type].delete(user_id)
    tasks_db.delete_where(lambda t: t.get("user_id") == user_id and t.get("user_type") == user_type)
    flash("{} '{}' and related tasks deleted.".format(USER_TYPE_LABELS[user_type], user["name"]), "success")
    return redirect(url_for(PAGE_ENDPOINT[user_type]))


@app.route("/profile/<user_type>/<user_id>")
def profile(user_type, user_id):
    user = find_user(user_type, user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("dashboard"))

    user_tasks = [t for t in tasks_db.all() if t.get("user_id") == user_id and t.get("user_type") == user_type]
    one_off = [t for t in user_tasks if not is_recurring(t)]
    pending = sorted(
        [t for t in one_off if not t.get("completed")],
        key=lambda t: (t.get("date", ""), t.get("time", "")),
    )
    completed = sorted(
        [t for t in one_off if t.get("completed")],
        key=lambda t: (t.get("date", ""), t.get("time", "")),
        reverse=True,
    )
    daily_reminders = sorted(
        [attach_recurring_flags(t) for t in user_tasks if is_recurring(t)],
        key=lambda t: t.get("time", ""),
    )

    current = now()
    reminders = []
    for t in pending:
        dt = task_datetime(t)
        if dt and dt >= current:
            reminders.append((dt, t))
    reminders.sort(key=lambda pair: pair[0])
    reminders = [t for _, t in reminders]

    return render_template(
        "profile.html",
        active_page=PAGE_ENDPOINT[user_type].replace("_page", ""),
        user=user,
        user_type=user_type,
        type_label=USER_TYPE_LABELS[user_type],
        back_url=url_for(PAGE_ENDPOINT[user_type]),
        pending_tasks=pending,
        completed_tasks=completed,
        daily_reminders=daily_reminders,
        reminders=reminders,
        activity=user.get("activity", []),
    )


# ---------- tasks & reminders ----------

@app.route("/tasks")
def tasks_page():
    all_tasks = tasks_db.all()
    one_off = [t for t in all_tasks if not is_recurring(t)]
    pending = sorted(
        [attach_user_name(t) for t in one_off if not t.get("completed")],
        key=lambda t: (t.get("date", ""), t.get("time", "")),
    )
    completed = sorted(
        [attach_user_name(t) for t in one_off if t.get("completed")],
        key=lambda t: (t.get("date", ""), t.get("time", "")),
        reverse=True,
    )
    daily_reminders = sorted(
        [attach_user_name(t) for t in all_tasks if is_recurring(t)],
        key=lambda t: t.get("time", ""),
    )
    return render_template(
        "tasks.html",
        active_page="tasks",
        pending_tasks=pending,
        completed_tasks=completed,
        daily_reminders=daily_reminders,
        weekday_labels=WEEKDAY_LABELS,
        users=all_users_grouped(),
    )


@app.route("/people")
def people_page():
    grouped = all_users_grouped()
    faces = [attach_linked_name(face) for face in face_service.list_faces()]
    face_by_user = {
        (face.get("user_type"), face.get("user_id")): face
        for face in faces if face.get("user_type") and face.get("user_id")
    }
    people = []
    for user_type, users in grouped.items():
        for user in users:
            people.append({
                "id": user["id"], "type": user_type, "name": user.get("name", "Unknown"),
                "age": user.get("age"), "face": face_by_user.get((user_type, user["id"])),
                "task_count": sum(1 for task in tasks_db.all()
                                  if task.get("user_type") == user_type
                                  and task.get("user_id") == user["id"]
                                  and task_is_pending_now(task)),
            })
    return render_template("people.html", active_page="people", people=people)


@app.route("/activity")
def activity_page():
    events = []
    for user_type, users in all_users_grouped().items():
        for user in users:
            events.extend({"name": user.get("name", "Unknown"), "user_type": user_type,
                           "timestamp": item.get("timestamp", ""), "event": item.get("event", "")}
                          for item in user.get("activity", []))
    events.sort(key=lambda event: event["timestamp"], reverse=True)
    return render_template("activity.html", active_page="activity", events=events)


def extract_repeat_days(data):
    """repeat_days comes from checkboxes - request.form (has .getlist) for
    the manual form, or a plain list in the chat-confirm JSON payload."""
    if hasattr(data, "getlist"):
        raw = data.getlist("repeat_days")
    else:
        raw = data.get("repeat_days") or []
    days = set()
    for value in raw:
        try:
            day = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= day <= 6:
            days.add(day)
    return sorted(days)


def create_task(data):
    """Shared by the manual Add Task modal and the AI chat confirm step.
    `data` just needs a `.get(key)` method (works for request.form or a dict).
    A task is either one-off (needs date+time) or a recurring reminder
    (repeat_days + time, no date needed) - like a phone clock alarm."""
    record, errors = task_record(data)
    if errors:
        return None, errors

    task = tasks_db.add(record)
    log_activity(record["user_type"], record["user_id"], "Task added: {}".format(record["title"]))
    return task, []


def task_record(data):
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip()
    user_choice = data.get("user_choice") or ""
    user_type, _, user_id = user_choice.partition(":")
    date = (data.get("date") or "").strip()
    time_ = (data.get("time") or "").strip()
    repeat_days = extract_repeat_days(data)

    errors = []
    if not title:
        errors.append("Task title is required.")
    if not find_user(user_type, user_id):
        errors.append("A valid associated user is required.")
    if not time_:
        errors.append("Time is required.")
    if repeat_days:
        date = ""
    else:
        if not date:
            errors.append("Date is required.")
        if date and time_:
            try:
                datetime.strptime("{} {}".format(date, time_), "%Y-%m-%d %H:%M")
            except ValueError:
                errors.append("Invalid date or time.")

    if errors:
        return None, errors

    return ({
        "title": title,
        "description": description,
        "user_type": user_type,
        "user_id": user_id,
        "date": date,
        "time": time_,
        "completed": False,
        "repeat_days": repeat_days,
        "completed_dates": [],
    }, [])


@app.route("/tasks/add", methods=["POST"])
def add_task():
    task, errors = create_task(request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("tasks_page"))

    flash("Task '{}' added successfully.".format(task["title"]), "success")
    return redirect(url_for("tasks_page"))


@app.route("/tasks/edit/<task_id>", methods=["POST"])
def edit_task(task_id):
    task = tasks_db.get(task_id)
    if not task:
        flash("Task not found.", "error")
        return redirect(url_for("tasks_page"))
    record, errors = task_record(request.form)
    if errors:
        for err in errors:
            flash(err, "error")
    else:
        record["completed"] = task.get("completed", False)
        record["completed_dates"] = task.get("completed_dates", [])
        tasks_db.update(task_id, record)
        log_activity(record["user_type"], record["user_id"], "Task updated: {}".format(record["title"]))
        flash("Task updated.", "success")
    return redirect(url_for("tasks_page"))


@app.route("/tasks/complete/<task_id>", methods=["POST"])
def toggle_task(task_id):
    task = tasks_db.get(task_id)
    if not task:
        flash("Task not found.", "error")
        return redirect(url_for("tasks_page"))

    if is_recurring(task):
        dates = list(task.get("completed_dates") or [])
        today = today_str()
        if today in dates:
            dates.remove(today)
            new_status = False
        else:
            dates.append(today)
            new_status = True
        tasks_db.update(task_id, {"completed_dates": dates})
    else:
        new_status = not task.get("completed", False)
        tasks_db.update(task_id, {"completed": new_status})

    if new_status:
        log_activity(task.get("user_type"), task.get("user_id"), "Task completed: {}".format(task.get("title")))
        flash("Task '{}' marked completed.".format(task["title"]), "success")
    else:
        log_activity(task.get("user_type"), task.get("user_id"), "Task reopened: {}".format(task.get("title")))
        flash("Task '{}' marked pending.".format(task["title"]), "success")
    return redirect(url_for("tasks_page"))


@app.route("/tasks/delete/<task_id>", methods=["POST"])
def delete_task(task_id):
    task = tasks_db.get(task_id)
    if not task:
        flash("Task not found.", "error")
        return redirect(url_for("tasks_page"))

    tasks_db.delete(task_id)
    flash("Task '{}' deleted.".format(task["title"]), "success")
    return redirect(url_for("tasks_page"))


# ---------- AI chat ----------

def match_users(person_name):
    """Case-insensitive substring match of person_name against every user's
    name. Returns a list of {"type", "id", "name"} candidates."""
    if not person_name:
        return []
    needle = person_name.strip().lower()
    if not needle:
        return []
    matches = []
    for user_type, users in all_users_grouped().items():
        for u in users:
            if needle in u["name"].lower() or u["name"].lower() in needle:
                matches.append({"type": user_type, "id": u["id"], "name": u["name"]})
    return matches


def extract_mentions(message):
    """Find every '@Name' mention in message that matches a known profile.
    Exact (case-insensitive) name match only - the assistant's @ autocomplete
    always inserts the full name, so this stays reliable without needing a
    fuzzy regex. Returns a de-duplicated list of {"type", "id", "name"}."""
    lowered = (message or "").lower()
    seen = set()
    mentions = []
    for user_type, users in all_users_grouped().items():
        for u in users:
            key = (user_type, u["id"])
            if key in seen:
                continue
            if "@" + u["name"].lower() in lowered:
                seen.add(key)
                mentions.append({"type": user_type, "id": u["id"], "name": u["name"]})
    return mentions


def format_person_schedule(mention):
    """Plain-text (no AI call) summary of one person's pending tasks,
    soonest first - deterministic, so it can't hallucinate task data."""
    user = find_user(mention["type"], mention["id"])
    if not user:
        return "{} - I couldn't find that profile anymore.".format(mention["name"])

    pending = [
        t for t in tasks_db.all()
        if t.get("user_type") == mention["type"] and t.get("user_id") == mention["id"]
        and task_is_pending_now(t)
    ]
    if not pending:
        return "{} has no upcoming tasks or reminders scheduled.".format(user["name"])

    pending.sort(key=lambda t: (t.get("date") or "9999-99-99", t.get("time") or "99:99"))
    lines = ["{}'s upcoming tasks:".format(user["name"])]
    for t in pending:
        lines.append("- {} ({})".format(t.get("title") or "Untitled", task_when_label(t)))
    return "\n".join(lines)


QUERY_PHRASES = (
    "my schedule", "my tasks", "my reminders", "today's tasks", "todays tasks",
    "today's schedule", "todays schedule", "what's on my schedule", "whats on my schedule",
    "what do i have today", "what's on today", "whats on today", "my to-do", "my todo",
    "pending tasks", "anything scheduled", "what's scheduled", "whats scheduled",
    "my previous task", "my previous tasks", "my upcoming task", "my upcoming tasks",
    "my pending task", "my pending tasks",
)


def is_schedule_query(message):
    """True for "what's on my schedule today"-style questions - checked
    before the task-creation intent so "remind"/"task" in a query doesn't
    get misread as a request to create a new one."""
    lowered = (message or "").lower()
    return any(phrase in lowered for phrase in QUERY_PHRASES)


def format_today_schedule():
    """Plain-text (no AI call) summary of today's tasks plus upcoming
    reminders across everyone - the same data as the dashboard."""
    todays_tasks, upcoming_reminders = get_today_and_upcoming()

    lines = []
    if todays_tasks:
        lines.append("Today's tasks:")
        for t in todays_tasks:
            lines.append("- {} ({}) - {}".format(
                t.get("title") or "Untitled", t.get("time") or "no time set", t.get("user_name"),
            ))
    else:
        lines.append("Nothing scheduled for today.")

    if upcoming_reminders:
        lines.append("")
        lines.append("Upcoming reminders:")
        for t in upcoming_reminders:
            lines.append("- {} ({}) - {}".format(
                t.get("title") or "Untitled", task_when_label(t), t.get("user_name"),
            ))

    return "\n".join(lines)


def resolve_active_person(active_user):
    """`active_user` is a "type:id" string the frontend sends when a face
    has been recognized on the Aura camera widget - lets "my tasks" /
    "schedule my task" resolve to that person without an explicit
    @mention. Returns a {"type", "id", "name"} dict, or None."""
    user_type, _, user_id = (active_user or "").partition(":")
    user = find_user(user_type, user_id)
    if not user:
        return None
    return {"type": user_type, "id": user_id, "name": user["name"]}


@app.route("/chat", methods=["POST"])
def chat():
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    history = payload.get("history") or []
    active_person = resolve_active_person(payload.get("active_user"))
    speak_reply = bool(payload.get("speak"))

    def respond_with(body):
        if speak_reply and body.get("reply"):
            try:
                from services import esp32_speaker_service
                esp32_speaker_service.speak_async(body["reply"])
            except Exception:
                pass
        return jsonify(body)

    if not message:
        return respond_with({"type": "message", "reply": "Say something and I'll take a look."})

    if ai_service.detect_assessment_request(message):
        mentioned = extract_mentions(message)
        selected_person = mentioned[0] if len(mentioned) == 1 else active_person
        return respond_with({
            "type": "assessment_setup",
            "reply": "Let's set up an interactive assessment. Choose a person, topic, and question length.",
            "assessment": {
                "topic": ai_service.extract_assessment_topic(message),
                "user_choice": "{}:{}".format(selected_person["type"], selected_person["id"])
                if selected_person else "",
            },
        })

    if ai_service.is_alarm_query(message):
        active_alarms = [alarm for alarm in alarms_db.all() if alarm.get("enabled", True)]
        if not active_alarms:
            reply = "There are no active alarms. You can ask me to set one, or open the Alarms page."
        else:
            active_alarms.sort(key=lambda alarm: alarm.get("time", ""))
            lines = ["Your active alarms:"]
            for alarm in active_alarms:
                days = sorted(alarm.get("repeat_days") or list(range(7)))
                repeat = "Daily" if days == list(range(7)) else ", ".join(WEEKDAY_LABELS[day] for day in days)
                lines.append("- {} at {} ({})".format(alarm.get("label", "Alarm"), alarm.get("time", ""), repeat))
            reply = "\n".join(lines)
        return respond_with({"type": "message", "reply": reply})

    if ai_service.detect_alarm_create_intent(message):
        alarm_details = ai_service.extract_alarm_details(message)
        if not alarm_details:
            return respond_with({"type": "message", "reply": "What time should the alarm ring? Try “set an alarm for 7:30 AM.”"})
        return respond_with({
            "type": "alarm_confirm",
            "reply": "I found an alarm request. Check its time and repeat days before saving:",
            "alarm": alarm_details,
        })

    mentions = extract_mentions(message)
    if mentions:
        reply = "\n\n".join(format_person_schedule(m) for m in mentions)
        return respond_with({"type": "message", "reply": reply})

    if is_schedule_query(message):
        if active_person:
            return respond_with({"type": "message", "reply": format_person_schedule(active_person)})
        return respond_with({"type": "message", "reply": format_today_schedule()})

    try:
        if ai_service.detect_intent(message) == "schedule":
            details = ai_service.extract_task_details(message, today_str())
            if details:
                matches = match_users(details["person_name"])
                best_guess = ""
                if len(matches) == 1:
                    best_guess = "{}:{}".format(matches[0]["type"], matches[0]["id"])
                elif not matches and active_person:
                    best_guess = "{}:{}".format(active_person["type"], active_person["id"])
                return respond_with({
                    "type": "confirm",
                    "reply": "Here's what I'll schedule - check the details and confirm:",
                    "task": {
                        "title": details["title"],
                        "description": details["description"],
                        "date": details["date"],
                        "time": details["time"],
                        "user_choice": best_guess,
                    },
                    "user_matches": matches,
                })
        reply = ai_service.chat_reply(message, history)
        return respond_with({"type": "message", "reply": reply})
    except Exception:
        return respond_with({
            "type": "message",
            "reply": "Sorry, I couldn't reach the AI service. Check your AI_PROVIDER API key and network connection.",
        })


@app.route("/chat/confirm", methods=["POST"])
def chat_confirm():
    payload = request.get_json(silent=True) or {}
    task, errors = create_task(payload)
    if errors:
        return jsonify({"success": False, "errors": errors})
    reply = "Done! I've scheduled '{}'.".format(task["title"])
    if payload.get("speak"):
        try:
            from services import esp32_speaker_service
            esp32_speaker_service.speak_async(reply)
        except Exception:
            pass
    return jsonify({"success": True, "reply": reply})


@app.route("/chat/confirm-alarm", methods=["POST"])
def chat_confirm_alarm():
    payload = request.get_json(silent=True) or {}
    alarm, error = alarm_form_record(payload)
    if error:
        return jsonify({"success": False, "errors": [error]})
    created = alarms_db.add(alarm)
    reply = "Alarm saved: {} at {}.".format(created["label"], created["time"])
    if payload.get("speak"):
        try:
            from services import esp32_speaker_service
            esp32_speaker_service.speak_async(reply)
        except Exception:
            pass
    return jsonify({"success": True, "reply": reply})


def assessment_question_payload(assessment, index):
    question = assessment["questions"][index]
    return {
        "index": index,
        "number": index + 1,
        "total": len(assessment["questions"]),
        "question": question["question"],
        "options": question["options"],
    }


@app.route("/assessments/start", methods=["POST"])
def assessment_start():
    payload = request.get_json(silent=True) or {}
    user_type, _, user_id = (payload.get("user_choice") or "").partition(":")
    user = find_user(user_type, user_id)
    if not user:
        return jsonify({"success": False, "error": "Choose a valid person first."}), 400
    topic = (payload.get("topic") or "").strip()
    try:
        question_count = int(payload.get("question_count", 5))
    except (TypeError, ValueError):
        question_count = 5
    try:
        questions = ai_service.generate_assessment_questions(topic, question_count)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "Aura couldn't reach the AI provider. Check its API key and try again."}), 503

    assessment = assessments_db.add({
        "user_type": user_type,
        "user_id": user_id,
        "user_name": user["name"],
        "topic": topic,
        "questions": questions,
        "current_index": 0,
        "answers": [],
        "score": 0,
        "status": "in_progress",
        "created_at": now().isoformat(timespec="seconds"),
    })
    return jsonify({
        "success": True,
        "assessment_id": assessment["id"],
        "person_name": user["name"],
        "topic": topic,
        "question": assessment_question_payload(assessment, 0),
    })


@app.route("/assessments/<assessment_id>/answer", methods=["POST"])
def assessment_answer(assessment_id):
    assessment = assessments_db.get(assessment_id)
    if not assessment or assessment.get("status") != "in_progress":
        return jsonify({"success": False, "error": "This assessment is no longer active."}), 404
    payload = request.get_json(silent=True) or {}
    try:
        index = int(payload.get("index"))
        selected = int(payload.get("selected"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Choose one answer."}), 400
    if index != assessment.get("current_index") or not 0 <= selected < 4:
        return jsonify({"success": False, "error": "That answer is no longer current."}), 409

    question = assessment["questions"][index]
    correct = selected == question["answer_index"]
    answers = list(assessment.get("answers") or [])
    answers.append({"index": index, "selected": selected, "correct": correct})
    score = assessment.get("score", 0) + (1 if correct else 0)
    next_index = index + 1
    complete = next_index >= len(assessment["questions"])
    fields = {"answers": answers, "score": score, "current_index": next_index}
    if complete:
        fields.update({"status": "completed", "completed_at": now().isoformat(timespec="seconds")})
    assessments_db.update(assessment_id, fields)

    if complete:
        log_activity(
            assessment["user_type"], assessment["user_id"],
            "Assessment completed: {} ({}/{} correct)".format(
                assessment["topic"], score, len(assessment["questions"]),
            ),
        )
    response = {
        "success": True,
        "correct": correct,
        "correct_option": question["answer_index"],
        "explanation": question.get("explanation", ""),
        "complete": complete,
        "score": score,
        "total": len(assessment["questions"]),
    }
    if not complete:
        response["next_question"] = assessment_question_payload(assessment, next_index)
    return jsonify(response)


@app.route("/chat/voice", methods=["POST"])
def chat_voice():
    audio_file = request.files.get("audio")
    if not audio_file:
        return jsonify({"success": False, "error": "No audio received."})

    try:
        text = voice_service.transcribe_wav(audio_file.read())
    except Exception:
        return jsonify({
            "success": False,
            "error": "Voice transcription isn't available. Make sure openai-whisper is installed.",
        })

    if not text:
        return jsonify({"success": False, "error": "Didn't catch that - try again."})
    return jsonify({"success": True, "text": text})


# ---------- reminders (alarms / popups) ----------

@app.route("/reminders/upcoming", methods=["GET"])
def reminders_upcoming():
    """Return only today's reminders whose scheduled time has arrived."""
    users_by_key = {
        (user_type, user["id"]): user
        for user_type, users in all_users_grouped().items()
        for user in users
    }
    due = reminder_service.due_reminders(tasks_db.all(), users_by_key, now())
    for reminder in due:
        if reminder["is_recurring"]:
            reminder["repeat_label"] = repeat_label({"repeat_days": reminder["repeat_days"]})
    return jsonify({"reminders": due})


@app.route("/reminders/dismiss/<reminder_id>", methods=["POST"])
def reminders_dismiss(reminder_id):
    """Mark a due reminder's current occurrence as completed."""
    task = tasks_db.get(reminder_id)
    if not task:
        return jsonify({"success": False, "error": "Reminder not found."}), 404

    user = find_user(task.get("user_type"), task.get("user_id"))
    users_by_key = {(task.get("user_type"), task.get("user_id")): user} if user else {}
    if not reminder_service.due_reminders([task], users_by_key, now()):
        return jsonify({"success": False, "error": "Reminder is not due."}), 409

    if is_recurring(task):
        dates = list(task.get("completed_dates") or [])
        today = today_str()
        if today not in dates:
            dates.append(today)
        tasks_db.update(reminder_id, {"completed_dates": dates})
    else:
        tasks_db.update(reminder_id, {"completed": True})

    log_activity(task.get("user_type"), task.get("user_id"),
                 "Reminder dismissed: {}".format(task.get("title")))
    return jsonify({"success": True})


# ---------- persistent alarms ----------

@app.route("/alarms")
def alarms_page():
    alarms = alarms_db.all()
    alarms.sort(key=lambda alarm: (not alarm.get("enabled", True), alarm.get("time", "")))
    for alarm in alarms:
        days = sorted(alarm.get("repeat_days") or list(range(7)))
        alarm["repeat_label"] = "Daily" if days == list(range(7)) else ", ".join(WEEKDAY_LABELS[day] for day in days)
    return render_template("alarms.html", active_page="alarms", alarms=alarms,
                           weekday_labels=WEEKDAY_LABELS)


def alarm_form_record(data, previous=None):
    label = (data.get("label") or "").strip()
    time_ = (data.get("time") or "").strip()
    repeat_days = extract_repeat_days(data)
    if not repeat_days:
        repeat_days = list(range(7))
    if not label:
        return None, "Alarm label is required."
    try:
        datetime.strptime(time_, "%H:%M")
    except ValueError:
        return None, "Choose a valid alarm time."
    return {
        "label": label, "time": time_, "repeat_days": repeat_days,
        "enabled": (data.get("enabled") == "on") if hasattr(data, "getlist") else bool(data.get("enabled", True)),
        "last_fired_date": (previous or {}).get("last_fired_date", ""),
        "snoozed_until": "",
    }, None


@app.route("/alarms/add", methods=["POST"])
def add_alarm():
    alarm, error = alarm_form_record(request.form)
    if error:
        flash(error, "error")
    else:
        alarms_db.add(alarm)
        flash("Alarm saved.", "success")
    return redirect(url_for("alarms_page"))


@app.route("/alarms/edit/<alarm_id>", methods=["POST"])
def edit_alarm(alarm_id):
    previous = alarms_db.get(alarm_id)
    if not previous:
        flash("Alarm not found.", "error")
        return redirect(url_for("alarms_page"))
    alarm, error = alarm_form_record(request.form, previous)
    if error:
        flash(error, "error")
    else:
        alarms_db.update(alarm_id, alarm)
        flash("Alarm updated.", "success")
    return redirect(url_for("alarms_page"))


@app.route("/alarms/toggle/<alarm_id>", methods=["POST"])
def toggle_alarm(alarm_id):
    alarm = alarms_db.get(alarm_id)
    if alarm:
        alarms_db.update(alarm_id, {"enabled": not alarm.get("enabled", True)})
        flash("Alarm {}.".format("enabled" if not alarm.get("enabled", True) else "disabled"), "success")
    return redirect(url_for("alarms_page"))


@app.route("/alarms/delete/<alarm_id>", methods=["POST"])
def delete_alarm(alarm_id):
    alarms_db.delete(alarm_id)
    flash("Alarm deleted.", "success")
    return redirect(url_for("alarms_page"))


@app.route("/alarms/due")
def alarms_due():
    today = today_str()
    ringing = [alarm for alarm in alarms_db.all()
               if alarm.get("enabled", True) and alarm.get("ringing_date") == today]
    if not ringing:
        ringing = alarm_service.eligible_alarms(alarms_db.all(), now())
    return jsonify({"alarms": ringing})


@app.route("/alarms/<alarm_id>/dismiss", methods=["POST"])
def dismiss_alarm(alarm_id):
    alarm = alarms_db.get(alarm_id)
    if not alarm:
        return jsonify({"success": False}), 404
    alarms_db.update(alarm_id, {"last_fired_date": today_str(), "snoozed_until": "", "ringing_date": ""})
    return jsonify({"success": True})


@app.route("/alarms/<alarm_id>/snooze", methods=["POST"])
def snooze_alarm(alarm_id):
    if not alarms_db.get(alarm_id):
        return jsonify({"success": False}), 404
    alarms_db.update(alarm_id, {"snoozed_until": (now().replace(second=0, microsecond=0) + timedelta(minutes=5)).isoformat(), "ringing_date": ""})
    return jsonify({"success": True})


def alarm_scheduler_loop():
    """Persist due state while Flask is running, regardless of open pages."""
    while True:
        current = now()
        for alarm in alarm_service.eligible_alarms(alarms_db.all(), current):
            alarms_db.update(alarm["id"], {"ringing_date": current.date().isoformat()})
        time.sleep(10)


def start_alarm_scheduler():
    if os.environ.get("AURA_DISABLE_ALARM_SCHEDULER") == "1":
        return
    # In Flask's debug reloader, only start in the serving child process.
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    threading.Thread(target=alarm_scheduler_loop, name="aura-alarm-scheduler", daemon=True).start()


@app.route("/assistant")
def assistant_page():
    return render_template("assistant.html", active_page="assistant")


# ---------- vision (simulation + face recognition) ----------

RECOGNIZE_COOLDOWN_SECONDS = 60
_recognize_last_greet = {}
_recognize_event_id = 0


@app.route("/vision")
def vision_page():
    return render_template(
        "vision.html",
        active_page="vision",
        faces=[attach_linked_name(f) for f in face_service.list_faces()],
        camera_mode=camera_service.manager.get_mode(),
    )


@app.route("/vision/status")
def vision_status():
    """Lets any page (Vision, or the compact widget on Aura) sync its UI
    to the camera's real current mode on load, instead of assuming
    "off" - the camera is a single shared resource, so a mode started
    from one page is visible from any other."""
    return jsonify({"mode": camera_service.manager.get_mode()})


@app.route("/vision/simulation/start", methods=["POST"])
def vision_simulation_start():
    ok, error = camera_service.manager.switch_mode(camera_service.MODE_SIMULATION)
    return jsonify({"success": ok, "error": error})


@app.route("/vision/simulation/stop", methods=["POST"])
def vision_simulation_stop():
    camera_service.manager.stop()
    return jsonify({"success": True})


@app.route("/vision/simulation/stream")
def vision_simulation_stream():
    return Response(
        camera_service.manager.mjpeg_generator(camera_service.MODE_SIMULATION),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/vision/faces/start", methods=["POST"])
def vision_faces_start():
    ok, error = camera_service.manager.switch_mode(camera_service.MODE_FACE_REGISTER)
    return jsonify({"success": ok, "error": error})


@app.route("/vision/faces/stop", methods=["POST"])
def vision_faces_stop():
    camera_service.manager.stop()
    return jsonify({"success": True})


@app.route("/vision/faces/stream")
def vision_faces_stream():
    return Response(
        camera_service.manager.mjpeg_generator(camera_service.MODE_FACE_REGISTER),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/vision/faces/capture", methods=["POST"])
def vision_faces_capture():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    user_choice = payload.get("user_choice") or ""
    user_type, _, user_id = user_choice.partition(":")

    if not name:
        return jsonify({"success": False, "error": "Name is required."})
    if camera_service.manager.get_mode() != camera_service.MODE_FACE_REGISTER:
        return jsonify({"success": False, "error": "Start the camera first."})

    samples = []
    for _ in range(face_service.MAX_CAPTURE_SAMPLES):
        frame = camera_service.manager.get_raw_frame()
        if frame is not None:
            _, crop = face_service.detect_face(frame)
            if crop is not None:
                samples.append(crop)
        if len(samples) >= face_service.MAX_CAPTURE_SAMPLES:
            break
        time.sleep(0.2)

    record, error = face_service.register(name, user_type, user_id, samples)
    if error:
        return jsonify({"success": False, "error": error})
    return jsonify({"success": True, "face": {"id": record["id"], "name": record["name"]}})


@app.route("/vision/faces/delete/<face_id>", methods=["POST"])
def vision_faces_delete(face_id):
    face_service.delete(face_id)
    flash("Face removed.", "success")
    return redirect(url_for("vision_page"))


@app.route("/vision/recognize/start", methods=["POST"])
def vision_recognize_start():
    ok, error = camera_service.manager.switch_mode(camera_service.MODE_FACE_WATCH)
    return jsonify({"success": ok, "error": error})


@app.route("/vision/recognize/stop", methods=["POST"])
def vision_recognize_stop():
    camera_service.manager.stop()
    return jsonify({"success": True})


@app.route("/vision/recognize/stream")
def vision_recognize_stream():
    return Response(
        camera_service.manager.mjpeg_generator(camera_service.MODE_FACE_WATCH),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/vision/recognize/status")
def vision_recognize_status():
    global _recognize_event_id

    if camera_service.manager.get_mode() != camera_service.MODE_FACE_WATCH:
        return jsonify({"active": False, "event": None})

    result = camera_service.manager.get_watch_result()
    if not result:
        return jsonify({"active": True, "event": None})

    face = result["face"]
    face_id = face["id"]
    now_ts = time.time()
    if now_ts - _recognize_last_greet.get(face_id, 0) < RECOGNIZE_COOLDOWN_SECONDS:
        return jsonify({"active": True, "event": None})

    _recognize_last_greet[face_id] = now_ts
    _recognize_event_id += 1

    display_name = face["name"]
    schedule_text = None
    if face.get("user_type") and face.get("user_id"):
        linked_user = find_user(face["user_type"], face["user_id"])
    else:
        linked_user = None
    if linked_user:
        display_name = linked_user.get("name") or display_name
        schedule_text = format_person_schedule(
            {"type": face["user_type"], "id": face["user_id"], "name": display_name}
        )

    return jsonify({
        "active": True,
        "event": {
            "event_id": _recognize_event_id,
            "name": display_name,
            "user_type": face.get("user_type") or None,
            "user_id": face.get("user_id") or None,
            "greeting": "Hey, hi {}!".format(display_name),
            "schedule_text": schedule_text,
        },
    })


# ---------- settings ----------

@app.route("/settings")
def settings_page():
    return render_template("settings.html", active_page="settings")


@app.route("/settings/save", methods=["POST"])
def save_settings():
    owner_name = (request.form.get("owner_name") or "").strip()
    time_format = request.form.get("time_format")
    theme = request.form.get("theme")

    errors = []
    if not owner_name:
        errors.append("Owner name is required.")
    if time_format not in ("12h", "24h"):
        errors.append("Invalid time format.")
    if theme not in ("dark", "light"):
        errors.append("Invalid theme.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("settings_page"))

    settings_db.update({"owner_name": owner_name, "time_format": time_format, "theme": theme})
    flash("Settings saved successfully.", "success")
    return redirect(url_for("settings_page"))


@app.route("/settings/theme", methods=["POST"])
def set_theme():
    payload = request.get_json(silent=True) or {}
    theme = payload.get("theme")
    if theme not in ("dark", "light"):
        return jsonify({"success": False}), 400
    settings_db.update({"theme": theme})
    return jsonify({"success": True})


@app.route("/settings/clear-completed", methods=["POST"])
def clear_completed():
    removed = tasks_db.delete_where(lambda t: t.get("completed"))
    flash("Cleared {} completed task(s).".format(removed), "success")
    return redirect(url_for("settings_page"))


if __name__ == "__main__":
    # threaded=True: the /vision/*/stream MJPEG endpoints hold a connection
    # open, which would otherwise stall every other request (status polls,
    # page loads) behind the dev server's single worker thread.
    # host="0.0.0.0": listen on all interfaces so the app is reachable both
    # at http://127.0.0.1:5000 and at http://<this-machine's-LAN-ip>:5000.
    port = int(os.environ.get("PORT", 5000))
    app.debug = True
    start_alarm_scheduler()
    app.run(host="0.0.0.0", port=port, debug=True, threaded=True)
