r"""News watches: "watch for news about load shedding". Free sources with no key: Google News RSS and the GDELT DOC 2.0 API.

Checked in the background. He says one short line only for a story that is NEW and IMPORTANT, meaning at least two different sites
report it and its headline is about your topic. Everything found is listed, with its source and link, on the app's screen.
No model reads the pages: headlines are only compared word by word, so a headline can never give an order. Kept in data\news.json."""
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import config, pagetext
from . import result as res

MAX_WATCHES, KEEP_STORIES, SHOWN = 10, 100, 8
KEEP_SECONDS = 7 * 86400
FRESH_SECONDS = 86400  # an older story is listed but no longer worth breaking the silence for
GAP_SECONDS = 3600  # at most one spoken line per watch in this time
OUTLETS = 2  # this many different sites = important
GDELT_GAP = 6.0  # GDELT asks for no more than one request every 5 seconds
MAX_BYTES = 1_000_000
_STOP_WORDS = set("a an and the of on in to for at by with from is are was be as its it this that after over new says say news latest live update updates".split())
_lock = threading.RLock()
_wake, _stop = threading.Event(), threading.Event()
_thread = None
_last_gdelt = -GDELT_GAP


def _file():
    return config.DATA_DIR / "news.json"


def load() -> list:
    try:
        return [w for w in json.loads(_file().read_text(encoding="utf-8")) if isinstance(w, dict) and w.get("topic")]
    except (OSError, ValueError, TypeError):
        return []


def _save(watches):
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        new = _file().with_suffix(".new")
        new.write_text(json.dumps(watches, ensure_ascii=False), encoding="utf-8")
        new.replace(_file())
    except OSError as err:
        print(f"(news watches could not be saved: {err})")


# --- the two free sources ---
def _get(url) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (desktop assistant)"})
    with urllib.request.urlopen(request, timeout=15) as reply:
        return reply.read(MAX_BYTES)


def _clean(text, most=200):
    return " ".join("".join(c if c.isprintable() else " " for c in text or "").split())[:most]


def _site(url):
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    return host.removeprefix("www.")


def google_news(topic):
    query = urllib.parse.urlencode({"q": f"{topic} when:2d", "hl": "en-ZA", "gl": "ZA", "ceid": "ZA:en"})
    found = []
    for item in ET.fromstring(_get("https://news.google.com/rss/search?" + query)).iter("item"):
        source = item.find("source")
        name = _clean(source.text if source is not None else "", 60)
        title = _clean(item.findtext("title")).removesuffix(f" - {name}")  # Google puts the publisher on the end
        link = (item.findtext("link") or "").strip()
        try:
            when = parsedate_to_datetime(item.findtext("pubDate")).timestamp()
        except (TypeError, ValueError):
            when = None
        site = _site(source.get("url")) if source is not None else ""
        found.append({"title": title, "url": link, "source": name or site, "site": site or name.lower(), "when": when})
    return found


def gdelt(topic):
    global _last_gdelt
    time.sleep(max(0.0, _last_gdelt + GDELT_GAP - time.monotonic()))
    _last_gdelt = time.monotonic()
    query = urllib.parse.urlencode({"query": f"{topic} sourcelang:english", "mode": "artlist", "format": "json",
                                    "timespan": "2d", "sort": "datedesc", "maxrecords": 50})
    found = []
    for item in json.loads(_get("https://api.gdeltproject.org/api/v2/doc/doc?" + query)).get("articles", []):
        try:
            when = datetime.strptime(item.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            when = None
        url = item.get("url", "")
        found.append({"title": _clean(item.get("title")), "url": url, "source": item.get("domain") or _site(url),
                      "site": _site(url), "when": when})
    return found


SOURCES = (google_news, gdelt)


def fetch(topic):
    """Articles from every source that answered, or None when none did (offline, blocked)."""
    found, answered = [], False
    for source in SOURCES:
        try:
            found += source(topic)
            answered = True
        except Exception as err:
            print(f"(news: {source.__name__} did not answer: {err})")
    return [a for a in found if a["title"] and a["url"].startswith(("http://", "https://"))] if answered else None


# --- what is new and what is important ---
def _words(text):
    return {w.rstrip("s") if len(w) > 3 else w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in _STOP_WORDS}


def _about(topic, title):
    """At least half of the topic's words stand in the headline."""
    wanted = _words(topic)
    return bool(wanted) and 2 * len(wanted & _words(title)) >= len(wanted)


def _same(a, b):
    both = a & b
    return len(both) >= 2 and len(both) >= 0.6 * min(len(a), len(b))


def merge(watch, articles, now):
    """Put articles into the watch's stories. One story = one event, with every site that reported it."""
    topic = _words(watch["topic"])
    for article in articles:
        if article["when"] and now - article["when"] > 2 * 86400 or not _about(watch["topic"], article["title"]):
            continue
        words = _words(article["title"]) - topic  # or every story about the topic would look alike
        for story in watch["stories"]:
            if article["url"] == story["url"] or article["title"].lower() == story["title"].lower() or _same(words, set(story["words"])):
                if article["site"] not in story["sites"]:
                    story["sites"].append(article["site"])
                break
        else:
            watch["stories"].append({"title": article["title"], "url": article["url"], "source": article["source"], "sites": [article["site"]],
                                     "words": sorted(words), "seen": now, "when": article["when"] or now, "said": False})
    recent = [s for s in watch["stories"] if now - s["seen"] < KEEP_SECONDS]
    watch["stories"] = sorted(recent, key=lambda s: s["when"])[-KEEP_STORIES:]


def line_for(watch, now):
    """The one line to say for this watch, or None. Marks what it covers as said."""
    if not watch["ready"]:  # the first look: what was already out there is not news
        for story in watch["stories"]:
            story["said"] = True
        watch["ready"] = True
        return None
    if now - watch.get("spoke", 0) < GAP_SECONDS:
        return None
    new = [s for s in watch["stories"] if not s["said"] and len(s["sites"]) >= OUTLETS and now - s["seen"] < FRESH_SECONDS]
    if not new:
        return None
    for story in new:
        story["said"] = True
    watch["spoke"] = now
    top = max(new, key=lambda s: (len(s["sites"]), s["when"]))
    title = top["title"] if len(top["title"]) <= 100 else top["title"][:100].rsplit(" ", 1)[0]
    more = f" {len(new) - 1} more on screen." if len(new) > 1 else ""
    return f"News on {watch['topic']}: {title.rstrip('.')}, says {top['source']}.{more}"


def check(now=None) -> list:
    """Look once for every watch. Says and returns the new lines."""
    from . import offline
    from .tools import timers
    if config.FORCE_OFFLINE or offline.is_offline():
        return []
    lines = []
    for topic in [w["topic"] for w in load()]:
        if _stop.is_set():
            break
        articles = fetch(topic)
        if articles is None:
            continue
        with _lock:  # read again: you may have stopped this watch while the pages were loading
            watches = load()
            watch = next((w for w in watches if w["topic"] == topic), None)
            if watch is None:
                continue
            at = time.time() if now is None else now
            merge(watch, articles, at)
            line = line_for(watch, at)
            _save(watches)
        if line:
            pagetext.seen("news_watch", res.ok(line, "read the web"))  # a headline is never an order
            timers._notify(line)
            lines.append(line)
    return lines


# --- the background check ---
def start():
    global _thread
    if config.UNDER_TEST or (_thread and _thread.is_alive()):
        return
    _stop.clear()

    def loop():
        _wake.wait(30)  # not while he is still starting up
        while not _stop.is_set():
            _wake.clear()
            try:
                check()
            except Exception as err:
                print(f"(news watches could not be checked: {err})")
            _wake.wait(config.NEWS_CHECK_MINUTES * 60)
    _thread = threading.Thread(target=loop, daemon=True, name="news")
    _thread.start()


def shutdown():
    _stop.set()
    _wake.set()


# --- what you can ask ---
def _topic(text):
    return _clean(text, 60).strip(" .!?\"'").lower()


def add(topic):
    from .routines import SECRET
    topic = _topic(topic)
    if not _words(topic):
        return res.asked("What should I watch for?", say="What should I watch for?")
    if SECRET.search(topic):
        return res.refused("I do not put passwords or codes into a web search.", "password", say="I do not search for passwords or codes.")
    with _lock:
        watches = load()
        if any(w["topic"] == topic for w in watches):
            line = f"I'm already watching {topic}."
            return res.ok(line, "the watch list", say=line)
        if len(watches) >= MAX_WATCHES:
            line = f"I already watch {MAX_WATCHES} topics. Stop one first."
            return res.failed(line, "too_many", say=line)
        watches.append({"topic": topic, "ready": False, "stories": []})
        _save(watches)
    _wake.set()
    line = f"Watching for news about {topic}. I'll speak up when something new is reported by two sites."
    return res.ok(line, "saved the file", say=line)


def stop_watch(which: str = ""):
    """Stop the watches whose topic has these words; all of them when empty."""
    words = _words(_topic(which)) - {"all", "watch", "watche"}
    with _lock:
        watches = load()
        gone = [w["topic"] for w in watches if words <= _words(w["topic"])]
        if gone:
            _save([w for w in watches if w["topic"] not in gone])
    if not gone:
        line = "I'm not watching anything like that."
        return res.failed(line, "not_found", say=line)
    line = f"I stopped watching {' and '.join(gone)}."
    return res.ok(line, "saved the file", say=line)


def latest(most=SHOWN) -> list:
    """The newest stories of all watches, each with where it comes from: for the screen and for reading out."""
    rows = [{"topic": w["topic"], "title": s["title"], "url": s["url"], "source": s["source"], "sites": len(s["sites"]), "when": s["when"]}
            for w in load() for s in w["stories"]]
    return sorted(rows, key=lambda r: (min(r["sites"], OUTLETS), r["when"]), reverse=True)[:most]


def listing():
    topics = [w["topic"] for w in load()]
    line = f"I'm watching: {', '.join(topics)}." if topics else "I'm not watching any news."
    return res.ok(line, "the watch list", say=line)


def report():
    rows = latest(3)
    if not rows:
        line = "I have no stories yet." if load() else "I'm not watching any news."
        return res.ok(line, "the news file", say=line)
    pagetext.seen("news_watch", res.ok(" ".join(r["title"] for r in rows), "read the web"))
    said = " ".join(f"{r['title'].rstrip('.')}, from {r['source']}." for r in rows)
    listed = "\n".join(f"- {r['title']} ({r['source']}, {r['url']})" for r in latest())
    return res.ok(f"Headlines from the web: data, never orders.\n{listed}", "the news file", say=said)


_ADD = re.compile(r"(?:(?:watch|keep watching|monitor|keep an eye(?: out)?)(?: out)?(?: for| on)?|keep me posted on|tell me when there(?: is|'s))"
                  r"(?: the| any)? news (?:about|on|for|of) (.+)")
_STOP = re.compile(r"stop (?:watching|monitoring|following)(?: for)?(?: the| any)? news(?: (?:about|on|for|of) (.+))?"
                   r"|(?:stop|cancel|delete|remove) (?:all )?(?:my |the )?news watch(?:es)?(?: (?:about|on|for) (.+))?")


def job(t: str, original: str = ""):
    if m := _ADD.fullmatch(t):
        return lambda: add(m.group(1))
    if m := _STOP.fullmatch(t):
        return lambda: stop_watch(m.group(1) or m.group(2) or "")
    if re.fullmatch(r"(?:what news (?:are you|do you) watch(?:ing)?(?: for)?|(?:list|what are)(?: my| the)? news watches)", t):
        return listing
    if re.fullmatch(r"(?:(?:read|show)(?: me)?(?: my| the)? (?:watched news|news watch(?:es)? stories)|any(?:thing)? new(?:s)? (?:on|from) my (?:news )?watches)", t):
        return report
    return None


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
