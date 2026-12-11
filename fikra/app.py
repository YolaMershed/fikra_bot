"""One hourly step: pick a topic, write a fact, send, remember."""

import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Config, Topic
from .history import History
from .writer import Fact, write_fact

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Post:
    topic: Topic
    fact: Fact
    text: str   # Telegram HTML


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


def make_post(config: Config, history: History, gemini_clients: list) -> Post:
    topic = config.topics[history.next_topic_index([t.id for t in config.topics])]
    logger.info("Topic: %s", topic.id)
    fact = write_fact(gemini_clients, topic, history.recent_titles())
    return Post(topic, fact, format_message(topic, fact))
