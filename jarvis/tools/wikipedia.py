"""Wikipedia lookup. Online: the free Wikipedia REST API (nothing to download).
Offline: says so, then answers from the small local Ollama model, labelled as unverified."""
import json
import urllib.error
import urllib.parse
import urllib.request

from .. import ollama_api

# Wikimedia asks API clients to identify themselves. Generic on purpose: no personal details.
USER_AGENT = "JarvisVoiceAssistant/1.0 (personal learning project)"
HOST = "https://en.wikipedia.org"


class _NotFound(Exception):
    pass


class _Offline(Exception):
    pass


def _get(url: str) -> dict:
    """The only function that touches the network (tests replace it)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch(url: str) -> dict:
    try:
        return _get(url)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise _NotFound() from err
        raise _Offline(f"HTTP {err.code}") from err  # 429/5xx: treat as not usable right now
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
        raise _Offline(str(err)) from err


def _summary(topic: str) -> str:
    search = _fetch(f"{HOST}/w/rest.php/v1/search/title?" + urllib.parse.urlencode({"q": topic, "limit": 1}))
    pages = search.get("pages") or []
    if not pages:
        raise _NotFound()
    page = _fetch(f"{HOST}/api/rest_v1/page/summary/" + urllib.parse.quote(pages[0]["key"], safe=""))
    text = (page.get("extract") or "").strip()
    if not text:
        raise _NotFound()
    return f"{page.get('title', topic)} (Wikipedia): {text}"


def _offline_answer(topic: str, why: str) -> str:
    head = f"(Offline, so I cannot reach Wikipedia: {why}.)"
    try:
        text = ollama_api.answer(
            f"In two or three short sentences, what is: {topic}? If you are not sure, say you are not sure.",
            "You answer from memory only. Never invent facts, dates or quotes.")
    except ollama_api.OllamaUnavailable as err:
        return f"{head} The local model is not available either ({err}), so I cannot answer that offline."
    if not text:
        return f"{head} The local model gave no answer."
    return f"{head} UNVERIFIED answer from the local model, not from Wikipedia: {text}"


def wikipedia_lookup(topic: str) -> str:
    """Look a topic up on Wikipedia and return the start of the article. Works online only;
    offline it answers from a small local model and says the answer is unverified."""
    topic = topic.strip()
    if not topic:
        return "Tell me what to look up."
    try:
        return _summary(topic)
    except _NotFound:
        return f"Wikipedia has no article matching '{topic}'."
    except _Offline as err:
        return _offline_answer(topic, str(err))
