"""Ask Gemini for one short Arabic fact about a topic."""

import logging
from dataclasses import dataclass

from .config import Topic
from .gemini import GeminiError

logger = logging.getLogger(__name__)

SYSTEM = """You write a popular Telegram channel that posts one fascinating fact per hour about TECHNOLOGY AND ARTIFICIAL INTELLIGENCE: how the devices, apps, AI and machines around us work, and the stories and names behind them. Readers are cultured, curious people who are NOT specialists: they love to keep learning how things work. They scroll fast; your post must make them stop, read to the end, and want to forward it to a friend.

Write ONE fact about the given topic. It must be about technology or AI (never general science, biology or history unrelated to technology):
- VARIETY matters: do not keep returning to chatbots and language models (ChatGPT, LLMs). Mention them only when the topic is specifically about them.
- Pick the most SURPRISING angle you can: something most people don't know, a real story, a "wait, really?" moment, a myth turned upside down. Never a textbook definition like "what is X".
- First sentence = the hook: the surprising fact itself, a bold question, or a short scene from a real story. No slow introductions ("in our modern world...", "have you ever wondered...").
- Then explain WHY or HOW in simple words, with one comparison from everyday life that makes it click.
- End with a punchline: a twist, a practical takeaway, or a thought that sticks.
- 60 to 110 words in "text". Short sentences. Simple, lively Modern Standard Arabic that anyone understands; no slang. Correct spelling (check hamza: تساءل، سؤال).
- If you use a technical word, explain it in plain words right away.
- Company and product names stay in English letters (Google, ChatGPT, TikTok).
- Be accurate. Only state numbers, dates and names you are sure of; otherwise leave them out. Never invent a story.
- No emojis, no hashtags, no links.
- Must be clearly different from every title in the "already posted" list.

Also return:
- title: a catchy Arabic title of at most 8 words that sparks curiosity (a question or a surprising statement) but still names the subject, so a reader can search for it.
- sources: 1 to 3 exact titles of existing ENGLISH Wikipedia articles that contain and confirm the specific facts in your text (names, places, dates, how it works). Every post is checked against these articles before it is published, so pick a fact those articles really confirm."""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "text": {"type": "STRING"},
        "sources": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["title", "text", "sources"],
}


@dataclass(frozen=True)
class Fact:
    title: str
    text: str
    sources: tuple[str, ...] = ()   # English Wikipedia titles used for the fact-check


def build_prompt(topic: Topic, recent_titles: list[str]) -> str:
    lines = [f"Topic: {topic.name}"]
    if topic.ideas:
        lines.append(f"Ideas to choose from (or anything similar): {topic.ideas}")
    if recent_titles:
        lines.append("Already posted (do not repeat these ideas):")
        lines += [f"- {t}" for t in recent_titles]
    return "\n".join(lines)


def write_fact(clients: list, topic: Topic, recent_titles: list[str]) -> Fact:
    """Try each Gemini client in order (main model, then fallback)."""
    prompt = build_prompt(topic, recent_titles)
    last_error: Exception | None = None
    for client in clients:
        try:
            data = client.generate_json(SYSTEM, prompt, SCHEMA, max_output_tokens=2048, temperature=0.8)
            return _to_fact(data)
        except (GeminiError, ValueError) as exc:
            logger.warning("Model %s failed: %s", getattr(client, "model", "?"), exc)
            last_error = exc
    raise GeminiError(f"all models failed; last error: {last_error}")


def _to_fact(data: object) -> Fact:
    if not isinstance(data, dict):
        raise ValueError("answer is not a JSON object")
    title = str(data.get("title") or "").strip()
    text = str(data.get("text") or "").strip()
    if not title or len(text) < 40:
        raise ValueError("answer has no title or the text is too short")
    sources = data.get("sources") or []
    if not isinstance(sources, list):
        sources = [sources]
    return Fact(title, text, tuple(str(s).strip() for s in sources if str(s).strip()))
