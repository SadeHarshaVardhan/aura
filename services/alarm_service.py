"""Date-aware alarm eligibility helpers backed by persistent alarm records."""

from datetime import datetime


def eligible_alarms(alarms, current=None):
    """Return enabled alarms due now, once per scheduled day.

    Alarm definitions and delivery markers live in the existing JSON database,
    so due state survives restarts and does not depend on a page timer.
    """
    current = current or datetime.now()
    today = current.date().isoformat()
    due = []
    for alarm in alarms:
        if not alarm.get("enabled", True):
            continue
        days = alarm.get("repeat_days") or list(range(7))
        if (current.weekday() not in days or alarm.get("last_fired_date") == today
                or alarm.get("ringing_date") == today):
            continue
        snoozed_until = alarm.get("snoozed_until") or ""
        if snoozed_until:
            try:
                if datetime.fromisoformat(snoozed_until) > current:
                    continue
            except ValueError:
                pass
        try:
            alarm_time = datetime.strptime(alarm.get("time", ""), "%H:%M").time()
        except (TypeError, ValueError):
            continue
        if alarm_time <= current.time():
            due.append(dict(alarm))
    return sorted(due, key=lambda alarm: (alarm.get("time", ""), alarm.get("label", "").lower()))
