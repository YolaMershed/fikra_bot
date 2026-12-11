"""Tests never touch the internet: Gemini and Telegram are fakes."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fikra.app import format_message, is_quiet, make_post, skip_reason
from fikra.config import PROJECT_ROOT, Config, Topic, load_config
from fikra.gemini import GeminiError
from fikra.history import History
from fikra.telegram import find_chats, send_to_all, TelegramError
from fikra.writer import Fact, write_fact

TOPICS = (Topic("ai", "الذكاء الاصطناعي", "ذكاء_اصطناعي", ""), Topic("tech", "تكنولوجيا", "تكنولوجيا", ""))
FACT = {"title": "كيف يتعلم الحاسوب؟", "text": "هل تساءلت يوماً " * 10}


def config(**overrides) -> Config:
    values = dict(quiet_start=23, quiet_end=8, timezone="", min_minutes_between=50,
                  model="m", fallback_model="", topics=TOPICS)
    values.update(overrides)
    return Config(**values)


class FakeGemini:
    def __init__(self, answer=None, error=None, model="m"):
        self.answer, self.error, self.model, self.prompts = answer, error, model, []

    def generate_json(self, system, prompt, schema, **kwargs):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answer


class QuietHoursTest(unittest.TestCase):
    def test_across_midnight(self):
        self.assertTrue(is_quiet(23, 23, 8))
        self.assertTrue(is_quiet(3, 23, 8))
        self.assertFalse(is_quiet(8, 23, 8))
        self.assertFalse(is_quiet(15, 23, 8))

    def test_same_day_and_disabled(self):
        self.assertTrue(is_quiet(13, 13, 15))
        self.assertFalse(is_quiet(15, 13, 15))
        self.assertFalse(is_quiet(3, 0, 0))

    def test_skip_reason_uses_time_zone_and_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = History(Path(tmp) / "h.json")
            noon_utc = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
            self.assertIsNone(skip_reason(config(timezone="UTC"), history, noon_utc))
            self.assertIn("quiet", skip_reason(config(timezone="UTC", quiet_start=11, quiet_end=13),
                                               history, noon_utc))
            history.add("ai", "x", now=noon_utc - timedelta(minutes=10))
            self.assertIn("less than", skip_reason(config(timezone="UTC"), history, noon_utc))


class HistoryTest(unittest.TestCase):
    def test_rotation_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data" / "h.json"
            history = History(path)
            self.assertEqual(history.next_topic_index(["ai", "tech"]), 0)
            history.add("ai", "عنوان")
            again = History(path)
            self.assertEqual(again.next_topic_index(["ai", "tech"]), 1)
            self.assertEqual(again.recent_titles(), ["عنوان"])
            again.add("tech", "ب")
            self.assertEqual(History(path).next_topic_index(["ai", "tech"]), 0)


class WriterTest(unittest.TestCase):
    def test_falls_back_to_second_model_and_sends_recent_titles(self):
        first = FakeGemini(error=GeminiError("busy"))
        second = FakeGemini(answer=FACT)
        fact = write_fact([first, second], TOPICS[0], ["عنوان قديم"])
        self.assertEqual(fact.title, FACT["title"])
        self.assertIn("عنوان قديم", second.prompts[0])

    def test_rejects_empty_answer(self):
        with self.assertRaises(GeminiError):
            write_fact([FakeGemini(answer={"title": "", "text": ""})], TOPICS[0], [])


class MessageTest(unittest.TestCase):
    def test_escapes_html(self):
        text = format_message(TOPICS[0], Fact("<b>x</b>", "a & b"))
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", text)
        self.assertIn("a &amp; b", text)
        self.assertNotIn("href", text)
        self.assertIn("#ذكاء_اصطناعي", text)

    def test_make_post_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            post = make_post(config(), History(Path(tmp) / "h.json"), [FakeGemini(answer=FACT)])
        self.assertEqual(post.topic.id, "ai")
        self.assertIn(FACT["title"], post.text)
        self.assertLess(len(post.text), 4096)


class TelegramTest(unittest.TestCase):
    def test_send_to_all_survives_one_failure(self):
        class Client:
            sent = []
            def send_message(self, chat_id, text):
                if chat_id == "bad":
                    raise TelegramError("blocked")
                self.sent.append(chat_id)
        self.assertEqual(send_to_all(Client(), "bad, @chan", "hi"), 1)
        with self.assertRaises(TelegramError):
            send_to_all(Client(), "bad", "hi")

    def test_find_chats_includes_channels(self):
        updates = [{"channel_post": {"chat": {"id": -100123, "title": "فكرة", "type": "channel"}}},
                   {"message": {"chat": {"id": 5, "first_name": "Sam", "type": "private"}}}]
        self.assertEqual(find_chats(updates), {"-100123": "فكرة (channel)", "5": "Sam (private)"})


class ConfigTest(unittest.TestCase):
    def test_shipped_config_loads(self):
        cfg = load_config(PROJECT_ROOT / "config.toml")
        self.assertGreaterEqual(len(cfg.topics), 2)


if __name__ == "__main__":
    unittest.main()
