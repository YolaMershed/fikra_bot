"""Tests never touch the internet: Gemini and Telegram are fakes."""

import io
import tempfile
import urllib.error
import urllib.parse
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import json

from fikra.app import NoCheckedFact, format_message, is_quiet, make_post, skip_reason
from fikra.checker import CheckUnavailable, check_fact
from fikra.config import PROJECT_ROOT, Config, Topic, load_config
from fikra.gemini import GeminiError
from fikra.history import History
from fikra.telegram import find_chats, send_to_all, TelegramError
from fikra.writer import Fact, write_fact

TOPICS = (Topic("ai", "الذكاء الاصطناعي", "ذكاء_اصطناعي", ""), Topic("tech", "تكنولوجيا", "تكنولوجيا", ""))
FACT = {"title": "كيف يتعلم الحاسوب؟", "text": "هل تساءلت يوماً " * 10, "sources": ["ARPANET"]}


def config(**overrides) -> Config:
    values = dict(quiet_start=23, quiet_end=8, timezone="", min_minutes_between=50,
                  writer_models=("w",), checker_models=("c",), topics=TOPICS)
    values.update(overrides)
    return Config(**values)


OK_CHECK = {"claims": [{"claim": "c", "evidence": "q", "status": "supported"}], "verdict": "ok", "title": "", "text": "", "problems": ""}
REJECT = {"claims": [{"claim": "c", "evidence": "q", "status": "supported"}], "verdict": "reject", "title": "", "text": "", "problems": "not true"}


def fixed_check(title="عنوان مصحح", text="نص مصحح " * 10):
    return {"claims": [{"claim": "c", "evidence": "q", "status": "supported"}], "verdict": "fixed", "title": title, "text": text, "problems": "wrong place"}


class FakeGemini:
    """Writer calls get `answer`; fact-check calls (schema has "verdict") get `checks` in turn."""

    def __init__(self, answer=None, error=None, model="m", checks=None, check_error=None):
        self.answer, self.error, self.model, self.prompts = answer, error, model, []
        self.checks = list(checks or [OK_CHECK])
        self.check_error = check_error
        self.check_prompts = []

    def generate_json(self, system, prompt, schema, **kwargs):
        if "verdict" in schema["properties"]:
            self.check_prompts.append(prompt)
            if self.check_error:
                raise self.check_error
            return self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answer


class FakeResponse(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


ARTICLE = "ARPANET sent its first message from UCLA to SRI in 1969. " * 10


def wiki(pages=None, search=None, fail=False):
    """Fake Wikipedia: pages = {title: text}; search = title returned by any search."""
    pages = pages if pages is not None else {"ARPANET": ARTICLE}
    def opener(request, timeout=None):
        if fail:
            raise urllib.error.URLError("offline")
        q = urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)
        if "srsearch" in q:
            body = {"query": {"search": [{"title": search}] if search else []}}
        else:
            title = q["titles"][0]
            page = {"title": title, "extract": pages[title]} if title in pages else {"title": title, "missing": True}
            body = {"query": {"pages": [page]}}
        return FakeResponse(json.dumps(body).encode())
    return opener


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


class RejectedMemoryTest(unittest.TestCase):
    def test_rejected_titles_are_avoided_but_do_not_count_as_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            history = History(path)
            t0 = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
            history.add("ai", "sent one", now=t0)
            history.add("tech", "bad idea", now=t0 + timedelta(hours=2), status="rejected")
            again = History(path)
            self.assertEqual(again.recent_titles(), ["sent one", "bad idea"])
            self.assertEqual(again.last_sent_at(), t0)
            self.assertEqual(again.next_topic_index(["ai", "tech"]), 1)

    def test_old_history_without_status_loads_as_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            path.write_text('[{"sent_at": "2026-12-10T12:00:00+00:00", "topic_id": "ai", "title": "x"}]',
                            encoding="utf-8")
            self.assertEqual(History(path).entries[0].status, "sent")

    def test_make_post_reports_rejected_titles(self):
        gemini = FakeGemini(answer=FACT, checks=[REJECT, OK_CHECK])
        with tempfile.TemporaryDirectory() as tmp:
            post = make_post(config(), History(Path(tmp) / "h.json"), [gemini], [gemini], wiki_opener=wiki())
        self.assertEqual(post.rejected, (FACT["title"],))
        with self.assertRaises(NoCheckedFact) as caught:
            with tempfile.TemporaryDirectory() as tmp:
                make_post(config(), History(Path(tmp) / "h.json"), [FakeGemini(answer=FACT, checks=[REJECT])],
                          [FakeGemini(answer=FACT, checks=[REJECT])], wiki_opener=wiki())
        self.assertEqual(len(caught.exception.rejected), 2)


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
            gemini = FakeGemini(answer=FACT)
            post = make_post(config(), History(Path(tmp) / "h.json"), [gemini], [gemini],
                             wiki_opener=wiki())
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




class CheckerTest(unittest.TestCase):
    FACT = Fact("عنوان", "نص " * 30, ("ARPANET",))

    def test_ok_keeps_fact_and_sends_source_text(self):
        gemini = FakeGemini()
        result = check_fact([gemini], self.FACT, opener=wiki())
        self.assertEqual((result.verdict, result.fact, result.sources), ("ok", self.FACT, 1))
        self.assertIn("UCLA to SRI", gemini.check_prompts[0])

    def test_fixed_uses_correction(self):
        result = check_fact([FakeGemini(checks=[fixed_check()])], self.FACT, opener=wiki())
        self.assertEqual((result.verdict, result.fact.title), ("fixed", "عنوان مصحح"))

    def test_missing_article_falls_back_to_search(self):
        fact = Fact("عنوان", "نص " * 30, ("Arpanet history",))
        result = check_fact([FakeGemini()], fact, opener=wiki(search="ARPANET"))
        self.assertEqual(result.sources, 1)

    def test_no_source_found_is_reject(self):
        gemini = FakeGemini()
        result = check_fact([gemini], self.FACT, opener=wiki(pages={}))
        self.assertEqual(result.verdict, "reject")
        self.assertEqual(gemini.check_prompts, [])

    def test_wikipedia_down_is_unavailable(self):
        with self.assertRaises(CheckUnavailable):
            check_fact([FakeGemini()], self.FACT, opener=wiki(fail=True))

    def test_ok_with_unsupported_claim_is_rejected(self):
        lenient = {"claims": [{"claim": "Hopper found the moth", "evidence": "", "status": "not_found"}],
                   "verdict": "ok", "title": "", "text": "", "problems": ""}
        result = check_fact([FakeGemini(checks=[lenient])], self.FACT, opener=wiki())
        self.assertEqual(result.verdict, "reject")
        self.assertIn("Hopper", result.problems)

    def test_falls_back_to_second_model(self):
        broken = FakeGemini(check_error=GeminiError("quota"))
        self.assertEqual(check_fact([broken, FakeGemini()], self.FACT, opener=wiki()).verdict, "ok")

    def test_bad_answers_are_unavailable(self):
        for bad in [{"verdict": "maybe"}, {"verdict": "fixed", "title": "", "text": ""}]:
            with self.assertRaises(CheckUnavailable):
                check_fact([FakeGemini(checks=[bad])], self.FACT, opener=wiki())


class MakePostCheckTest(unittest.TestCase):
    def run_post(self, gemini, opener=None):
        with tempfile.TemporaryDirectory() as tmp:
            return make_post(config(), History(Path(tmp) / "h.json"), [gemini], [gemini],
                             wiki_opener=opener or wiki())

    def test_sends_corrected_text(self):
        post = self.run_post(FakeGemini(answer=FACT, checks=[fixed_check()]))
        self.assertIn("عنوان مصحح", post.text)
        self.assertNotIn(FACT["title"], post.text)

    def test_rewrites_once_after_reject(self):
        gemini = FakeGemini(answer=FACT, checks=[REJECT, OK_CHECK])
        post = self.run_post(gemini)
        self.assertEqual(post.check.verdict, "ok")
        self.assertIn(FACT["title"], gemini.prompts[1])   # rejected title is avoided next time

    def test_skips_after_two_rejects(self):
        with self.assertRaises(NoCheckedFact):
            self.run_post(FakeGemini(answer=FACT, checks=[REJECT]))

    def test_never_posts_unchecked(self):
        with self.assertRaises(CheckUnavailable):
            self.run_post(FakeGemini(answer=FACT, check_error=GeminiError("down")))


if __name__ == "__main__":
    unittest.main()
