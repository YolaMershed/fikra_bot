"""Fikra bot: posts one simple fact to Telegram every hour.

Commands:
  python main.py preview          Write one fact and print it. Sends and saves nothing.
  python main.py telegram-test    Check the bot token works.
  python main.py telegram-chat-id Show chat/channel ids the bot can see.
  python main.py send             Send one fact now (ignores quiet hours).
  python main.py run              What the hourly schedule calls: send unless it's quiet hours.
  python main.py history          Show the last facts sent.
"""

import argparse
import logging
import sys
from pathlib import Path

from fikra.app import NoCheckedFact, make_post, skip_reason
from fikra.checker import CheckUnavailable
from fikra.config import DATA_DIR, ConfigError, get_secret, load_config, load_env_file
from fikra.gemini import GeminiClient, GeminiError
from fikra.history import History
from fikra.telegram import TelegramClient, TelegramError, find_chats, send_to_all

HISTORY_PATH = DATA_DIR / "history.json"
logger = logging.getLogger("fikra")


def gemini_clients(config, env):
    """(writer clients, checker clients). Each role uses only its own model."""
    key = get_secret("GEMINI_API_KEY", env)
    writers = [GeminiClient(key, model, timeout=150, retry_delays=(15,)) for model in config.writer_models]
    # Long fact-check prompts need time. No retries: a busy checker hands over to the next model.
    checkers = [GeminiClient(key, model, timeout=180, retry_delays=()) for model in config.checker_models]
    return writers, checkers


def cmd_preview(config, env, history) -> int:
    post = make_post(config, history, *gemini_clients(config, env))
    print(post.text)
    check = post.check
    print(f"\n(fact-check: {check.verdict}, {check.sources} web sources"
          + (f"; fixed: {check.problems}" if check.verdict == "fixed" and check.problems else "") + ")")
    print(f"(preview only: nothing sent or saved; {len(post.text)} characters)")
    return 0


def cmd_send(config, env, history, scheduled: bool) -> int:
    if scheduled:
        reason = skip_reason(config, history)
        if reason:
            logger.info("Skipped: %s", reason)
            return 0
    token = get_secret("TELEGRAM_BOT_TOKEN", env)
    chat_ids = get_secret("TELEGRAM_CHAT_ID", env)
    try:
        post = make_post(config, history, *gemini_clients(config, env))
    except NoCheckedFact as exc:
        remember_rejected(history, exc.rejected, config)
        logger.info("Skipped this slot: %s", exc)
        return 0
    except CheckUnavailable as exc:
        if not scheduled:
            raise
        # Busy or out-of-quota checker models are expected now and then: skip quietly
        # (a red GitHub run would e-mail the owner every time).
        logger.warning("Skipped this slot, nothing unchecked is posted: %s", exc)
        return 0
    except GeminiError as exc:
        # The writer models were busy (503), slow or out of quota (429): skip quietly.
        # Anything else (bad key, bad request) stays a visible error.
        if not scheduled or not any(sign in str(exc) for sign in ("HTTP 503", "HTTP 429", "network error")):
            raise
        logger.warning("Skipped this slot, the writer models are busy: %s", exc)
        return 0
    remember_rejected(history, post.rejected, config)
    delivered = send_to_all(TelegramClient(token), chat_ids, post.text)
    history.add(post.topic.id, post.fact.title)
    logger.info("Sent \"%s\" to %d chat(s)", post.fact.title, delivered)
    return 0


def remember_rejected(history, titles, config) -> None:
    """Save titles that failed the fact-check, so later runs pick other ideas."""
    topic = config.topics[history.next_topic_index([t.id for t in config.topics])].id
    for title in titles:
        history.add(topic, title, status="rejected")


def cmd_telegram_test(env) -> int:
    me = TelegramClient(get_secret("TELEGRAM_BOT_TOKEN", env)).get_me()
    print(f"OK: the token works for @{me.get('username')}")
    return 0


def cmd_chat_id(env) -> int:
    chats = find_chats(TelegramClient(get_secret("TELEGRAM_BOT_TOKEN", env)).get_updates())
    if not chats:
        print("No chats found. Send any message to the bot (or post in the channel where the bot "
              "is an admin), then run this again.")
        return 1
    for chat_id, name in chats.items():
        print(f"{chat_id}\t{name}")
    print("\nPut the one you want in TELEGRAM_CHAT_ID (several: separate with commas).")
    return 0


def cmd_history(history) -> int:
    if not history.entries:
        print("Nothing sent yet.")
    for entry in history.entries[-20:]:
        mark = "" if entry.status == "sent" else "  (rejected by fact-check, not sent)"
        print(f"{entry.sent_at}  [{entry.topic_id}]  {entry.title}{mark}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fikra: one simple fact every hour on Telegram.")
    parser.add_argument("--log-file", type=Path, help="also write the log to this file")
    parser.add_argument("command", nargs="?", default="preview",
                        choices=["preview", "send", "run", "telegram-test", "telegram-chat-id", "history"])
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):   # Arabic in the Windows console and log
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    handlers = [logging.StreamHandler()]
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    try:
        env = load_env_file()
        if args.command == "telegram-test":
            return cmd_telegram_test(env)
        if args.command == "telegram-chat-id":
            return cmd_chat_id(env)
        config = load_config()
        history = History(HISTORY_PATH)
        if args.command == "history":
            return cmd_history(history)
        if args.command == "preview":
            return cmd_preview(config, env, history)
        return cmd_send(config, env, history, scheduled=args.command == "run")
    except (ConfigError, GeminiError, TelegramError, CheckUnavailable, NoCheckedFact) as exc:
        logger.error("%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
