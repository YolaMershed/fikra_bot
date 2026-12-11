"""What was already posted, kept in a small JSON file (easy to save in git on a server)."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

KEEP_LAST = 1000


@dataclass(frozen=True)
class Entry:
    sent_at: str      # ISO time, UTC
    topic_id: str
    title: str
    status: str = "sent"   # "sent", or "rejected" (failed the fact-check; never tried again)


class History:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.entries: list[Entry] = []
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
            self.entries = [Entry(item["sent_at"], item["topic_id"], item["title"], item.get("status", "sent"))
                            for item in raw]

    def _sent(self) -> list[Entry]:
        return [e for e in self.entries if e.status == "sent"]

    def recent_titles(self, count: int = 80) -> list[str]:
        """Sent AND rejected titles, so the writer moves on from ideas that failed the check."""
        return [e.title for e in self.entries[-count:]]

    def last_sent_at(self) -> datetime | None:
        sent = self._sent()
        return datetime.fromisoformat(sent[-1].sent_at) if sent else None

    def next_topic_index(self, topic_ids: list[str]) -> int:
        """Take turns: the topic after the last one posted."""
        sent = self._sent()
        if sent and sent[-1].topic_id in topic_ids:
            return (topic_ids.index(sent[-1].topic_id) + 1) % len(topic_ids)
        return 0

    def add(self, topic_id: str, title: str, now: datetime | None = None, status: str = "sent") -> None:
        now = now or datetime.now(timezone.utc)
        self.entries.append(Entry(now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                  topic_id, title, status))
        self.entries = self.entries[-KEEP_LAST:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(e) for e in self.entries], ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)
