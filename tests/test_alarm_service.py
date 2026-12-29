import unittest
from datetime import datetime

from services.alarm_service import eligible_alarms


class EligibleAlarmsTests(unittest.TestCase):
    def setUp(self):
        self.current = datetime(2026, 12, 28, 7, 30)  # Monday
        self.alarm = {
            "id": "alarm-1", "label": "Morning", "time": "07:00",
            "repeat_days": [0, 1, 2, 3, 4], "enabled": True,
        }

    def test_returns_due_enabled_alarms_once_per_day(self):
        alarms = [self.alarm, dict(self.alarm, id="future", time="08:00"),
                  dict(self.alarm, id="paused", enabled=False),
                  dict(self.alarm, id="fired", last_fired_date="2026-12-28")]
        self.assertEqual([item["id"] for item in eligible_alarms(alarms, self.current)], ["alarm-1"])

    def test_respects_custom_days_and_snooze(self):
        weekend = dict(self.alarm, repeat_days=[5, 6])
        snoozed = dict(self.alarm, snoozed_until="2026-12-28T07:35:00")
        self.assertEqual(eligible_alarms([weekend], self.current), [])
        self.assertEqual(eligible_alarms([snoozed], self.current), [])
        self.assertEqual(len(eligible_alarms([snoozed], datetime(2026, 12, 28, 7, 36))), 1)


if __name__ == "__main__":
    unittest.main()
