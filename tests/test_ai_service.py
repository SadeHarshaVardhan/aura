import unittest
import json
from unittest.mock import patch

from services import ai_service


class DetectIntentTests(unittest.TestCase):
    def test_explicit_schedule_requests_are_detected(self):
        self.assertEqual(ai_service.detect_intent("Remind me to call Mom tomorrow"), "schedule")
        self.assertEqual(ai_service.detect_intent("Please add homework as a task"), "schedule")
        self.assertEqual(ai_service.detect_intent("Set a reminder for my appointment"), "schedule")
        self.assertEqual(ai_service.detect_intent("Book lunch for Friday"), "schedule")

    def test_casual_mentions_of_schedule_words_remain_conversation(self):
        self.assertEqual(ai_service.detect_intent("What does the word task mean?"), "chat")
        self.assertEqual(ai_service.detect_intent("I had a meeting yesterday"), "chat")
        self.assertEqual(ai_service.detect_intent("Can you remind me where we left off?"), "chat")

    def test_alarm_creation_is_separate_from_task_and_reminder_intent(self):
        text = "Set an alarm for 7:15 PM weekdays called Medication"
        self.assertTrue(ai_service.detect_alarm_create_intent(text))
        self.assertEqual(ai_service.detect_intent("Remind me to call Mom tomorrow"), "schedule")
        self.assertFalse(ai_service.detect_alarm_create_intent("Set a reminder for homework at 7"))
        self.assertFalse(ai_service.detect_alarm_create_intent("Remind me to set an alarm for 7"))
        self.assertFalse(ai_service.detect_alarm_create_intent("Don't set an alarm for 7"))

    def test_alarm_query_and_alarm_details_are_deterministic(self):
        self.assertTrue(ai_service.is_alarm_query("When is my next alarm?"))
        self.assertFalse(ai_service.is_alarm_query("Set an alarm for 7"))
        details = ai_service.extract_alarm_details(
            "Set an alarm for 7:15 PM weekdays called Medication"
        )
        self.assertEqual(details, {
            "label": "Medication", "time": "19:15", "repeat_days": [0, 1, 2, 3, 4],
        })

    def test_wake_request_defaults_daily_and_requires_a_time(self):
        details = ai_service.extract_alarm_details("Wake me up at 6:30 tomorrow")
        self.assertEqual(details["time"], "06:30")
        self.assertEqual(details["repeat_days"], list(range(7)))
        self.assertIsNone(ai_service.extract_alarm_details("Set an alarm"))


class ChatReplyTests(unittest.TestCase):
    def test_chat_reply_uses_recent_valid_context_without_system_turns(self):
        history = [
            {"role": "system", "content": "not trusted conversation history"},
            {"role": "user", "content": "I like short explanations"},
            {"role": "assistant", "content": "Got it."},
            {"role": "user", "content": "What is recursion?"},
            {"role": "assistant", "content": "A function calling itself."},
            {"role": "user", "content": 123},
        ]
        with patch.object(ai_service, "_complete", return_value="It repeats a smaller version.") as complete:
            reply = ai_service.chat_reply("Can you give an example?", history)

        self.assertEqual(reply, "It repeats a smaller version.")
        prompt, messages = complete.call_args.args
        self.assertIn("recent chat history", prompt)
        self.assertEqual(messages, [
            {"role": "user", "content": "I like short explanations"},
            {"role": "assistant", "content": "Got it."},
            {"role": "user", "content": "What is recursion?"},
            {"role": "assistant", "content": "A function calling itself."},
            {"role": "user", "content": "Can you give an example?"},
        ])
        self.assertEqual(complete.call_args.kwargs["max_tokens"], 300)

    def test_invalid_history_is_ignored(self):
        with patch.object(ai_service, "_complete", return_value="Hello.") as complete:
            ai_service.chat_reply("Hi", {"unexpected": "shape"})

        self.assertEqual(complete.call_args.args[1], [{"role": "user", "content": "Hi"}])


class AssessmentGenerationTests(unittest.TestCase):
    def test_quiz_phrases_enter_assessment_mode_and_extract_topic(self):
        self.assertTrue(ai_service.detect_assessment_request("Interactive assessment"))
        self.assertTrue(ai_service.detect_assessment_request("Can I take a quiz on fractions?"))
        self.assertTrue(ai_service.detect_assessment_request("Choose quiz"))
        self.assertFalse(ai_service.detect_assessment_request("What is a quiz?"))
        self.assertEqual(ai_service.extract_assessment_topic("Quiz me on fractions and decimals"), "fractions and decimals")

    def test_generates_and_validates_multiple_choice_questions(self):
        questions = [{
            "question": "What is 1/2 + 1/4?", "options": ["1/4", "2/4", "3/4", "1"],
            "answer_index": 2, "explanation": "Convert both fractions to fourths.",
        } for _ in range(3)]
        with patch.object(ai_service, "_complete", return_value=json.dumps({"questions": questions})):
            result = ai_service.generate_assessment_questions("Fractions", 3)
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0]["answer_index"], 2)

    def test_rejects_invalid_question_count_and_question_shape(self):
        with self.assertRaises(ValueError):
            ai_service.generate_assessment_questions("Fractions", 2)
        with patch.object(ai_service, "_complete", return_value='{"questions": []}'):
            with self.assertRaises(ValueError):
                ai_service.generate_assessment_questions("Fractions", 3)


if __name__ == "__main__":
    unittest.main()
