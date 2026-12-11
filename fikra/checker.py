"""Fact-check a written fact against real Wikipedia articles before it is sent.

The writer works from memory and can get a name, place or date wrong. So it
also names the English Wikipedia articles that back its fact. The checker
downloads the text of those articles (free, no key) and asks Gemini to compare
the post with them claim by claim. It then keeps the fact, fixes small errors,
or rejects it. A fact with no source text found is rejected.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from .gemini import GeminiError
from .writer import Fact

logger = logging.getLogger(__name__)

WIKI_API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "FikraBot/0.2 (Telegram fact channel; Python urllib)"
TIMEOUT_SECONDS = 20
MAX_SOURCES = 3
MAX_CHARS_PER_SOURCE = 10000

SYSTEM = """You are a strict fact-checker for an Arabic Telegram channel that explains technology and AI to curious non-specialists.

You get a post and the text of Wikipedia articles. Be skeptical: popular tech stories are often told wrong.

Step 1 - "claims": split the post into EVERY specific factual claim, in English: who did what, names and the person's gender, companies, universities and institutes, places, dates, numbers, "first"/"only"/"since then"/"that's why it is called" claims, and how-it-works explanations. For each claim give:
- evidence: a short EXACT quote from the sources that decides it (empty if none),
- status: "supported" (the quote confirms it), "contradicted" (the sources say otherwise) or "not_found" (the sources don't say).
Everyday comparisons ("it's like a library...") are not claims.

Step 2 - decide:
- "ok": ONLY if every claim is "supported". Return title and text unchanged.
- "fixed": the main idea is supported, but some claims are contradicted or not_found. Return the corrected title and text: fix what the sources contradict, remove details they don't support, and fix Arabic grammar such as the gender of a person. Change only what is needed; keep the same Arabic language, style and length. Every claim left in the corrected text must be supported.
- "reject": the main idea is contradicted by the sources, or the sources do not cover it.

Simplifications and everyday comparisons for non-specialists are fine as long as they are not false.
In "problems", write a short English note of what was wrong (empty if nothing)."""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "claims": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "claim": {"type": "STRING"},
                "evidence": {"type": "STRING"},
                "status": {"type": "STRING", "enum": ["supported", "contradicted", "not_found"]},
            },
            "required": ["claim", "evidence", "status"],
        }},
        "verdict": {"type": "STRING", "enum": ["ok", "fixed", "reject"]},
        "title": {"type": "STRING"},
        "text": {"type": "STRING"},
        "problems": {"type": "STRING"},
    },
    "required": ["claims", "verdict", "title", "text", "problems"],
}


class CheckUnavailable(Exception):
    """The check could not run (Wikipedia or every model failed): do not send unchecked."""


@dataclass(frozen=True)
class Source:
    title: str
    text: str


@dataclass(frozen=True)
class CheckResult:
    verdict: str        # ok / fixed / reject
    fact: Fact          # the fact to send (corrected when verdict is "fixed")
    problems: str
    sources: int


# --- Wikipedia --------------------------------------------------------------

def _get_json(opener: Callable, params: dict) -> dict:
    url = f"{WIKI_API}?{urllib.parse.urlencode({**params, 'format': 'json', 'formatversion': 2})}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read())


def _article_text(opener: Callable, title: str) -> Source | None:
    data = _get_json(opener, {"action": "query", "prop": "extracts", "explaintext": 1,
                              "redirects": 1, "titles": title})
    for page in data.get("query", {}).get("pages", []):
        text = (page.get("extract") or "").strip()
        if not page.get("missing") and len(text) > 200:
            return Source(page["title"], text[:MAX_CHARS_PER_SOURCE])
    return None


def _search_title(opener: Callable, query: str) -> str | None:
    data = _get_json(opener, {"action": "query", "list": "search", "srsearch": query, "srlimit": 1})
    results = data.get("query", {}).get("search", [])
    return results[0]["title"] if results else None


def fetch_sources(titles: list[str], opener: Callable = urllib.request.urlopen) -> list[Source]:
    """Download the named articles (or the closest search hit for each).

    Raises CheckUnavailable only when Wikipedia cannot be reached at all.
    """
    sources: list[Source] = []
    errors = 0
    for title in list(dict.fromkeys(t.strip() for t in titles if t.strip()))[:MAX_SOURCES]:
        try:
            source = _article_text(opener, title)
            if source is None:
                found = _search_title(opener, title)
                source = _article_text(opener, found) if found else None
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, KeyError) as exc:
            logger.warning("Wikipedia lookup for %r failed: %s", title, exc)
            errors += 1
            continue
        if source and source.title not in {s.title for s in sources}:
            sources.append(source)
    if not sources and errors:
        raise CheckUnavailable("Wikipedia could not be reached")
    return sources


# --- Checking ---------------------------------------------------------------

def build_prompt(fact: Fact, sources: list[Source]) -> str:
    parts = [f"POST\nTitle: {fact.title}\nText:\n{fact.text}\n"]
    for source in sources:
        parts.append(f"SOURCE: Wikipedia article \"{source.title}\"\n{source.text}\n")
    return "\n".join(parts)


def check_fact(clients: list, fact: Fact, opener: Callable = urllib.request.urlopen) -> CheckResult:
    sources = fetch_sources(list(fact.sources), opener)
    if not sources:
        logger.info("No Wikipedia source found for %r (%s)", fact.title, ", ".join(fact.sources) or "none named")
        return CheckResult("reject", fact, "no Wikipedia source found", 0)
    logger.info("Checking against: %s", ", ".join(s.title for s in sources))

    prompt = build_prompt(fact, sources)
    last_error = "no model available"
    for client in clients:
        model = getattr(client, "model", "?")
        try:
            result = _to_result(client.generate_json(SYSTEM, prompt, SCHEMA, max_output_tokens=8192,
                                                     temperature=0.0), fact, len(sources))
        except (GeminiError, ValueError) as exc:
            logger.warning("Fact-check with %s failed: %s", model, exc)
            last_error = str(exc)
            continue
        logger.info("Fact-check (%s): %s%s", model, result.verdict,
                    f" - {result.problems}" if result.problems else "")
        return result
    raise CheckUnavailable(f"fact-check could not run: {last_error}")


def _to_result(data: object, original: Fact, sources: int) -> CheckResult:
    if not isinstance(data, dict):
        raise ValueError("answer is not a JSON object")
    verdict = str(data.get("verdict", "")).strip().lower()
    if verdict not in ("ok", "fixed", "reject"):
        raise ValueError(f"unknown verdict {verdict!r}")
    problems = str(data.get("problems") or "").strip()
    claims = data.get("claims") or []
    if not isinstance(claims, list) or not claims:
        raise ValueError("the check listed no claims")
    weak = [c for c in claims if not isinstance(c, dict) or c.get("status") != "supported"
            or not str(c.get("evidence") or "").strip()]
    if verdict == "ok" and weak:
        # "ok" with unsupported claims is not believable: treat as rejected.
        names = "; ".join(str(c.get("claim", "?")) for c in weak if isinstance(c, dict))[:300]
        return CheckResult("reject", original, f"said ok but not supported: {names}", sources)
    if verdict == "fixed":
        title = str(data.get("title") or "").strip()
        text = str(data.get("text") or "").strip()
        if not title or len(text) < 40:
            raise ValueError("corrected fact is empty or too short")
        return CheckResult(verdict, Fact(title, text, original.sources), problems, sources)
    return CheckResult(verdict, original, problems, sources)
