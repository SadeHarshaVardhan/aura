import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as aura_app
from services.json_database import JsonDatabase


class AssessmentRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.assessments = JsonDatabase(str(Path(self.temp_dir.name) / "assessments.json"))
        self.student = {"id": "student-1", "name": "Riya"}
        self.db_patch = patch.object(aura_app, "assessments_db", self.assessments)
        self.user_patch = patch.object(aura_app, "find_user", return_value=self.student)
        self.log_patch = patch.object(aura_app, "log_activity")
        self.db_patch.start()
        self.user_patch.start()
        self.log_patch.start()
        self.client = aura_app.app.test_client()
        self.questions = [{
            "question": "What is 1/2 + 1/4?",
            "options": ["1/4", "2/4", "3/4", "1"],
            "answer_index": 2,
            "explanation": "Convert both fractions to fourths.",
        } for _ in range(3)]

    def tearDown(self):
        self.log_patch.stop()
        self.user_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_assessment_runs_one_question_at_a_time_and_saves_score(self):
        with patch.object(aura_app.ai_service, "generate_assessment_questions", return_value=self.questions):
            response = self.client.post("/assessments/start", json={
                "user_choice": "student:student-1", "topic": "Fractions", "question_count": 3,
            })
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["question"]["number"], 1)
        self.assertNotIn("answer_index", payload["question"])
        assessment_id = payload["assessment_id"]

        for index, selected in enumerate((2, 1, 2)):
            answer = self.client.post("/assessments/{}/answer".format(assessment_id), json={
                "index": index, "selected": selected,
            }).get_json()
            if index < 2:
                self.assertFalse(answer["complete"])
                self.assertEqual(answer["next_question"]["number"], index + 2)
            else:
                self.assertTrue(answer["complete"])
                self.assertEqual(answer["score"], 2)
                self.assertEqual(answer["total"], 3)

        saved = self.assessments.get(assessment_id)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["score"], 2)
        self.assertEqual(saved["user_name"], "Riya")

    def test_assessment_rejects_invalid_person_or_stale_answer(self):
        with patch.object(aura_app, "find_user", return_value=None):
            response = self.client.post("/assessments/start", json={
                "user_choice": "student:missing", "topic": "Fractions", "question_count": 3,
            })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.assessments.count(), 0)

    def test_chat_quiz_request_opens_assessment_setup_with_topic_prefilled(self):
        response = self.client.post("/chat", json={
            "message": "Take a quiz on fractions",
            "active_user": "student:student-1",
        })
        payload = response.get_json()
        self.assertEqual(payload["type"], "assessment_setup")
        self.assertEqual(payload["assessment"]["topic"], "fractions")
        self.assertEqual(payload["assessment"]["user_choice"], "student:student-1")


if __name__ == "__main__":
    unittest.main()
