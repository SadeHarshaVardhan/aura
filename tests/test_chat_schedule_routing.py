import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as aura_app
from services.json_database import JsonDatabase


class ChatScheduleRoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.alarms = JsonDatabase(str(root / "alarms.json"))
        self.tasks = JsonDatabase(str(root / "tasks.json"))
        self.alarm_patch = patch.object(aura_app, "alarms_db", self.alarms)
        self.task_patch = patch.object(aura_app, "tasks_db", self.tasks)
        self.alarm_patch.start()
        self.task_patch.start()
        self.client = aura_app.app.test_client()

    def tearDown(self):
        self.task_patch.stop()
        self.alarm_patch.stop()
        self.temp_dir.cleanup()

    def test_alarm_chat_request_confirms_and_saves_alarm_only(self):
        response = self.client.post("/chat", json={
            "message": "Set an alarm for 7:15 PM weekdays called Medication",
        })
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["type"], "alarm_confirm")
        self.assertEqual(payload["alarm"]["time"], "19:15")

        saved = self.client.post("/chat/confirm-alarm", json={
            "label": payload["alarm"]["label"],
            "time": payload["alarm"]["time"],
            "repeat_days": payload["alarm"]["repeat_days"],
            "enabled": True,
        }).get_json()
        self.assertTrue(saved["success"])
        self.assertEqual(self.alarms.count(), 1)
        self.assertEqual(self.tasks.count(), 0)

    def test_reminder_request_stays_on_task_confirmation_path(self):
        details = {
            "title": "Take medicine", "description": "", "person_name": "",
            "date": "2030-01-02", "time": "08:00",
        }
        with patch.object(aura_app.ai_service, "detect_intent", return_value="schedule"), \
             patch.object(aura_app.ai_service, "extract_task_details", return_value=details):
            response = self.client.post("/chat", json={"message": "Remind me to take medicine tomorrow at 8"})
        self.assertEqual(response.get_json()["type"], "confirm")
        self.assertEqual(self.alarms.count(), 0)


if __name__ == "__main__":
    unittest.main()
