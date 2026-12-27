"""Find reminders whose scheduled time has arrived for today's date."""

from datetime import datetime


def due_reminders(tasks, users_by_key, current=None):
    """Return pending reminders scheduled for today at or before `current`.

    Older one-off tasks are intentionally excluded so opening the assistant
    does not replay reminders from previous days.
    """
    current = current or datetime.now()
    today = current.date()
    due = []

    for task in tasks:
        if task.get("completed"):
            continue

        user = users_by_key.get((task.get("user_type"), task.get("user_id")))
        if user is None:
            continue

        try:
            scheduled_time = datetime.strptime(task.get("time", ""), "%H:%M").time()
        except (TypeError, ValueError):
            continue

        repeat_days = task.get("repeat_days") or []
        if repeat_days:
            if today.weekday() not in repeat_days or today.strftime("%Y-%m-%d") in (task.get("completed_dates") or []):
                continue
        else:
            try:
                scheduled_date = datetime.strptime(task.get("date", ""), "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue
            if scheduled_date != today:
                continue

        if scheduled_time > current.time():
            continue

        due.append({
            "id": task["id"],
            "occurrence_key": "{}:{}:{}".format(task["id"], today.isoformat(), task.get("time", "")),
            "title": task.get("title", "Untitled"),
            "description": task.get("description", ""),
            "user_name": user["name"],
            "user_type": task.get("user_type"),
            "user_id": task.get("user_id"),
            "date": today.isoformat(),
            "time": task.get("time", ""),
            "repeat_days": repeat_days,
            "is_recurring": bool(repeat_days),
        })

    due.sort(key=lambda reminder: (reminder["time"], reminder["title"].lower()))
    return due
