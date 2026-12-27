import unittest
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


if __name__ == "__main__":
    unittest.main()
