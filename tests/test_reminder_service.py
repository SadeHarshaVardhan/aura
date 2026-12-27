import unittest
from datetime import datetime

from services.reminder_service import due_reminders


class DueRemindersTests(unittest.TestCase):
    def setUp(self):
        self.user = {"name": "Riya"}
        self.users = {("student", "user-1"): self.user}
        self.now = datetime(2026, 12, 28, 9, 30)

    def task(self, **fields):
        task = {
            "id": "task-1",
            "title": "Medicine",
            "user_type": "student",
            "user_id": "user-1",
            "date": "2026-12-28",
            "time": "09:00",
            "completed": False,
            "repeat_days": [],
            "completed_dates": [],
        }
        task.update(fields)
        return task

    def test_includes_due_task_and_excludes_future_and_old_tasks(self):
        tasks = [
            self.task(),
            self.task(id="future", time="09:31"),
            self.task(id="old", date="2026-12-27"),
        ]

        reminders = due_reminders(tasks, self.users, self.now)

        self.assertEqual([item["id"] for item in reminders], ["task-1"])
        self.assertEqual(reminders[0]["occurrence_key"], "task-1:2026-12-28:09:00")

    def test_recurring_reminder_is_due_only_on_selected_uncompleted_weekdays(self):
        monday = self.task(repeat_days=[0])
        completed_today = self.task(
            id="done",
            repeat_days=[0],
            completed_dates=["2026-12-28"],
        )
        tuesday = self.task(id="tomorrow", repeat_days=[1])

        reminders = due_reminders([monday, completed_today, tuesday], self.users, self.now)

        self.assertEqual([item["id"] for item in reminders], ["task-1"])
        self.assertTrue(reminders[0]["is_recurring"])

    def test_skips_completed_tasks_missing_users_and_invalid_times(self):
        tasks = [
            self.task(completed=True),
            self.task(id="unknown", user_id="missing"),
            self.task(id="invalid", time="soon"),
        ]

        self.assertEqual(due_reminders(tasks, self.users, self.now), [])


if __name__ == "__main__":
    unittest.main()
