import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import app as aura_app
from services.json_database import JsonDatabase


class NotificationRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.tasks = JsonDatabase(str(root / "tasks.json"))
        self.alarms = JsonDatabase(str(root / "alarms.json"))
        self.user = {"id": "person-1", "name": "Riya"}
        self.patches = [
            patch.object(aura_app, "tasks_db", self.tasks),
            patch.object(aura_app, "alarms_db", self.alarms),
            patch.object(aura_app, "now", return_value=datetime(2030, 1, 7, 9, 30)),
            patch.object(aura_app, "all_users_grouped", return_value={
                "student": [self.user], "adult": [], "elderly": [],
            }),
            patch.object(aura_app, "find_user", return_value=self.user),
        ]
        for item in self.patches:
            item.start()
        self.client = aura_app.app.test_client()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def test_due_task_reminder_can_be_acknowledged(self):
        task = self.tasks.add({
            "title": "Medicine", "description": "", "user_type": "student",
            "user_id": "person-1", "date": "2030-01-07", "time": "09:00",
            "completed": False, "repeat_days": [], "completed_dates": [],
        })
        due = self.client.get("/reminders/upcoming").get_json()["reminders"]
        self.assertEqual([item["id"] for item in due], [task["id"]])
        self.assertTrue(self.client.post("/reminders/dismiss/" + task["id"]).get_json()["success"])
        self.assertEqual(self.client.get("/reminders/upcoming").get_json()["reminders"], [])

    def test_alarm_delivery_and_snooze_use_the_alarm_store_only(self):
        alarm = self.alarms.add({
            "label": "Wake up", "time": "09:00", "repeat_days": [0],
            "enabled": True, "last_fired_date": "", "snoozed_until": "",
        })
        due = self.client.get("/alarms/due").get_json()["alarms"]
        self.assertEqual([item["id"] for item in due], [alarm["id"]])
        self.assertTrue(self.client.post("/alarms/" + alarm["id"] + "/snooze").get_json()["success"])
        self.assertEqual(self.client.get("/alarms/due").get_json()["alarms"], [])
        self.assertEqual(self.tasks.count(), 0)


if __name__ == "__main__":
    unittest.main()
