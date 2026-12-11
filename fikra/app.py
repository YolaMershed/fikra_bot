"""One hourly step: pick a topic, write a fact, send, remember."""

import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .checker import CheckResult, check_fact
from .config import Config, Topic
from .history import History
from .writer import Fact, write_fact

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Post:
    topic: Topic
    fact: Fact
    text: str   # Telegram HTML
    check: CheckResult | None = None
    rejected: tuple[str, ...] = ()   # titles the fact-check threw out on the way


def local_now(tz_name: str, now_utc: datetime | None = None) -> datetime:
    now_utc = now_utc or datetime.now(timezone.utc)
    if tz_name:
        try:
            return now_utc.astimezone(ZoneInfo(tz_name))
        except ZoneInfoNotFoundError:
            # Windows has no time-zone database unless the "tzdata" package is installed.
            logger.warning("Time zone %r not found; using this computer's clock", tz_name)
    return now_utc.astimezone()


def is_quiet(hour: int, start: int, end: int) -> bool:
    if start == end:
        return False
    if start > end:                      # e.g. 23 -> 8 crosses midnight
        return hour >= start or hour < end
    return start <= hour < end


def skip_reason(config: Config, history: History, now_utc: datetime | None = None) -> str | None:
    """Why the scheduled run should not post now, or None to go ahead."""
    now_utc = now_utc or datetime.now(timezone.utc)
    local = local_now(config.timezone, now_utc)
    if is_quiet(local.hour, config.quiet_start, config.quiet_end):
        return f"quiet hours ({config.quiet_start}:00-{config.quiet_end}:00, now {local:%H:%M})"
    last = history.last_sent_at()
    if last and now_utc - last < timedelta(minutes=config.min_minutes_between):
        return f"last fact was sent at {last:%H:%M} UTC, less than {config.min_minutes_between} min ago"
    return None


def format_message(topic: Topic, fact: Fact) -> str:
    esc = html.escape
    parts = [f"💡 <b>{esc(fact.title)}</b>", "", esc(fact.text)]
    if topic.hashtag:
        parts += ["", "#" + esc(topic.hashtag.replace(" ", "_"))]
    return "\n".join(parts)


WRITE_ATTEMPTS = 2   # a rejected fact is rewritten once, then the hour is skipped


class NoCheckedFact(Exception):
    """Every written fact was rejected by the fact-check: skip this slot."""

    def __init__(self, message: str, rejected: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.rejected = rejected


def make_post(config: Config, history: History, writer_clients: list, checker_clients: list,
              wiki_opener=None) -> Post:
    """Write a fact and fact-check it against Wikipedia.

    Raises NoCheckedFact when the checker rejects every attempt, and
    CheckUnavailable when the check cannot run at all. Nothing unchecked is posted.
    """
    topic = config.topics[history.next_topic_index([t.id for t in config.topics])]
    logger.info("Topic: %s", topic.id)
    avoid = history.recent_titles()
    rejected: list[str] = []
    for _ in range(WRITE_ATTEMPTS):
        fact = write_fact(writer_clients, topic, avoid)
        result = check_fact(checker_clients, fact, **({"opener": wiki_opener} if wiki_opener else {}))
        if result.verdict != "reject":
            return Post(topic, result.fact, format_message(topic, result.fact), result, tuple(rejected))
        logger.info("Rejected %r: %s", fact.title, result.problems)
        rejected.append(fact.title)
        avoid = avoid + [fact.title]
    raise NoCheckedFact(f"all {WRITE_ATTEMPTS} facts on {topic.id!r} failed the fact-check", tuple(rejected))
