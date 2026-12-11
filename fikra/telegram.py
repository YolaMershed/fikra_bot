"""Minimal Telegram Bot API client, standard library only (adapted from Judy_Abbot).

The bot token is part of every request URL, so URLs are never logged and the
token is removed from every error message.
"""

import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
TIMEOUT_SECONDS = 15
MAX_MESSAGE_CHARS = 4096


class TelegramError(Exception):
    """A Telegram call failed. The message never contains the token."""


class TelegramClient:
    def __init__(self, token: str, opener: Callable = urllib.request.urlopen) -> None:
        self._token = token
        self._opener = opener

    def __repr__(self) -> str:
        return "TelegramClient(token='***')"

    def _redact(self, text: str) -> str:
        return text.replace(self._token, "***")

    def _call(self, method: str, payload: dict | None = None) -> object:
        request = urllib.request.Request(
            f"{API_BASE}/bot{self._token}/{method}",
            data=json.dumps(payload or {}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            try:
                description = json.loads(exc.read()).get("description", exc.reason)
            except Exception:
                description = exc.reason
            raise TelegramError(self._redact(f"{method} failed: HTTP {exc.code} {description}")) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            reason = getattr(exc, "reason", exc)
            raise TelegramError(self._redact(f"{method} failed: network error: {reason}")) from None
        try:
            result = json.loads(body)
        except ValueError:
            raise TelegramError(f"{method} failed: response was not JSON") from None
        if not result.get("ok"):
            raise TelegramError(self._redact(f"{method} failed: {result.get('description')}"))
        return result.get("result")

    def get_me(self) -> dict:
        return self._call("getMe")

    def get_updates(self) -> list[dict]:
        return self._call("getUpdates")

    def send_message(self, chat_id: str, text: str, parse_mode: str | None = "HTML") -> dict:
        if not text.strip():
            raise ValueError("Message text is empty")
        if len(text) > MAX_MESSAGE_CHARS:
            raise ValueError(f"Message is longer than {MAX_MESSAGE_CHARS} characters")
        payload = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        return self._call("sendMessage", payload)


def parse_chat_ids(value: str) -> list[str]:
    """"111, @my_channel" -> ["111", "@my_channel"]."""
    return list(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))


def send_to_all(client, chat_ids: str, text: str) -> int:
    """Send to every chat; one failing chat does not stop the others.

    Returns how many chats got it. Raises only if nobody did.
    """
    recipients = parse_chat_ids(chat_ids)
    if not recipients:
        raise TelegramError("sendMessage failed: no chat id to send to")
    failures = []
    for chat_id in recipients:
        try:
            client.send_message(chat_id, text)
        except TelegramError as exc:
            logger.warning("Delivery to chat %s failed: %s", chat_id, exc)
            failures.append(exc)
    if len(failures) == len(recipients):
        raise failures[0]
    return len(recipients) - len(failures)


def find_chats(updates: list[dict]) -> dict[str, str]:
    """{chat_id: "name (type)"} for private chats, groups and channels seen in getUpdates."""
    chats: dict[str, str] = {}
    for update in updates:
        message = (update.get("message") or update.get("edited_message")
                   or update.get("channel_post") or update.get("my_chat_member") or {})
        chat = message.get("chat") or {}
        if "id" not in chat:
            continue
        name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
        chats[str(chat["id"])] = f"{name or chat.get('username') or '(no name)'} ({chat.get('type', '?')})"
    return chats
