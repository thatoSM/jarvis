import json
import queue
import threading
import time
import urllib.parse
import urllib.request

from ddgs import DDGS

from .. import config, offline
from .. import result as res

GIVE_UP = 4.0  # seconds: an answer later than this is no use in a conversation


def _duck(query):
    return [(r["title"], r["body"], r["href"]) for r in DDGS(timeout=GIVE_UP).text(query, max_results=5)]


def _wikipedia(query):
    """Free, no key. Good for people, places and things; weak for news and prices, so it is only the second source."""
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": 3,
         "prop": "extracts", "exintro": 1, "explaintext": 1, "exsentences": 3})
    request = urllib.request.Request(url, headers={"User-Agent": "desktop-assistant/1.0"})
    with urllib.request.urlopen(request, timeout=GIVE_UP) as reply:
        pages = json.load(reply).get("query", {}).get("pages", {})
    return [(p["title"], p.get("extract", ""), "https://en.wikipedia.org/?curid=%d" % p["pageid"])
            for p in sorted(pages.values(), key=lambda p: p.get("index", 0)) if p.get("extract")]


SOURCES = (_duck, _wikipedia)
SECOND_WAIT = 1.0  # the web answers about news and prices better: wait this long for it after the encyclopedia is back


def _first_good(query, sources=None, give_up=GIVE_UP):
    """(results, last error). All sources run at once; the first source in the list wins if it is not far behind."""
    sources = sources or (SOURCES[:1] if config.UNDER_TEST else SOURCES)  # the offline tests stay off the internet
    done = queue.Queue()

    def run(i, source):
        try:
            done.put((i, source(query), None))
        except Exception as err:
            done.put((i, [], err))
    for i, source in enumerate(sources):
        threading.Thread(target=run, args=(i, source), daemon=True, name="search").start()
    end, best, error, left = time.monotonic() + give_up, None, None, len(sources)
    while left and (wait := end - time.monotonic()) > 0:
        try:
            i, results, err = done.get(timeout=wait)
        except queue.Empty:
            break
        left, error = left - 1, err or error
        if results and (best is None or i < best[0]):
            best = (i, results)
            if i == 0:
                break
            end = min(end, time.monotonic() + SECOND_WAIT)
    return (best[1] if best else []), error


def web_search(query: str) -> str:
    """Search the web and return the top results (title, snippet, link). It only reads: when the user wants to SEE a page
    ("find me the page about", "show me", "pull up"), open it with open_website.

    Args:
        query: What to search for.
    """
    results, err = _first_good(query)
    if not results:
        if offline.is_offline():
            return res.failed("I'm offline, so I can't search the web. " + offline.CAPABILITIES, "offline")
        if err is not None:  # network/rate-limit errors shouldn't crash the chat
            return res.failed(f"Search failed: {err}", "search_failed", say="The web search failed.")
        return res.ok("No results found.", "the search service")
    return res.ok("\n".join(f"- {title}: {body} ({link})" for title, body, link in results), "the search service")
