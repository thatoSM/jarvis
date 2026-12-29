"""Open a link on the web page in front by its words or its place in the list, then check that page is really in front.

WHY (29 December): with no name to go by, the model clicked guessed spots, landed on another page and said it was done."""
import re
import time
from urllib.parse import parse_qs, urlsplit

from .. import myrules, sight, uia, winfocus
from .. import result as res

SHOWN = 40
_read = [None]  # the address of the page whose list the model has been given: a bare number means that list
SETTLE = 6.0  # the longest a page gets to arrive
TITLE_AFTER = 5.0  # once the address is right: how long the title gets to catch up (a page swapped without a load is slow to)
_BROWSER_TAIL = re.compile(r"(?: and \d+ more pages?)?(?:\s+-\s+(?:personal|work|profile \d+))?\s+-\s+(?:google chrome|microsoft\u200b? edge|brave|mozilla firefox|opera)$", re.I)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (text or "").casefold()).split())


def _key(url: str) -> str:
    """An address as far as "is it the same page" goes: no www, no tracking, but the video or article number."""
    parts = urlsplit(url if "://" in (url or "") else "https://" + (url or ""))
    ident = parse_qs(parts.query)
    kept = "".join(f"&{k}={ident[k][0]}" for k in ("v", "q", "id", "p") if k in ident)
    return parts.netloc.lower().removeprefix("www.") + parts.path.rstrip("/") + kept


def _web(found) -> list:
    """The page's links, one per address (the longest words win: a picture and its title often go to the same place)."""
    rows, at = [], {}
    here = urlsplit(str((found or {}).get("url") or "")).netloc.lower().removeprefix("www.")
    for link in (found or {}).get("links") or []:
        url, name = str(link.get("url") or ""), " ".join(str(link.get("name") or "").split())
        # WHY not this site's own front page: it is the logo and the "Home" button, listed first, and never what "number 1" means
        if not re.match(r"https?://", url, re.I) or not name or (here and _key(url) == here):
            continue
        key = _key(url)
        if key in at:
            if len(name) > len(rows[at[key]]["name"]):
                rows[at[key]].update(name=name, i=link["i"])
            continue
        at[key] = len(rows)
        rows.append({"i": link["i"], "name": name, "url": url})
    return rows


def _listed(rows) -> str:
    return "\n".join(f"{n}. {r['name'][:100]}  ({urlsplit(r['url']).path[:60]})" for n, r in enumerate(rows[:SHOWN], 1))


def _front() -> str:
    return _BROWSER_TAIL.sub("", sight.foreground_title() or "")


def _there(handle, link, before: str) -> tuple:
    """(title, named): the title of the page in front when it is the chosen one, else "". named = the title itself says which page
    it is. Proof: a NEW title that names it, or its address."""
    end = time.monotonic() + SETTLE
    wanted = _plain(link["name"])

    def names(title):
        stem = _plain(re.split(r"\s+[-|\u2013\u2014]\s+(?=[^-|\u2013\u2014]*$)", title)[0])  # "Film name - YouTube" -> "film name"
        # WHY title != before: "Sidemen - YouTube" is part of a video's words too, and it was there before anything opened
        return title != before and len(stem) >= 8 and (stem[:40] in wanted or wanted[:40] in _plain(title))
    def shares(title):
        """With the address already right: a new title with a word of the link in it (not the site's own name after the dash)."""
        own = re.split(r"\s+[-|\u2013\u2014]\s+(?=[^-|\u2013\u2014]*$)", title)[0]
        return title != before and bool({w for w in _plain(own).split() if len(w) >= 4} & set(wanted.split())
                                        - set(_plain(urlsplit(link["url"]).netloc.replace(".", " ")).split()))
    while True:
        title = _front()
        if names(title):
            return title, True
        here = (uia.links(handle) or {}).get("url")
        if here and _key(here) == _key(link["url"]):
            # the address is the proof. The title can pass through the old one and a bare site name first: keep looking
            end = time.monotonic() + (TITLE_AFTER if SETTLE else 0)
            while not (names(_front()) or shares(_front())) and time.monotonic() < end:
                time.sleep(0.3)
            return _front() or here, names(_front()) or shares(_front())
        if time.monotonic() >= end:
            return "", False
        time.sleep(0.5)


def _page_links(handle) -> list:
    """WHY more than once: a browser builds the list of what is on a page only after it is first asked."""
    for attempt in range(3):
        if rows := _web(uia.links(handle)):
            return rows
        time.sleep(1.5 if attempt < 2 else 0)
    return []


def pc_open_link(name: str = "", number: int = 0, address_has: str = "") -> str:
    """Open a link, video or result on the web page in front, by words or list number, and check it opened. Nothing given: list them.

    Args:
        name: Words on the link.
        number: Place in the list, 1 = first (newest first on channels).
        address_has: Part of the address, e.g. "watch".
    """
    front = sight.foreground_title() or ""
    if not winfocus.is_browser(front):
        return res.failed("There is no web page in front. Open the page first with open_website.", "wrong_window",
                          say="There is no web page in front.")
    handle = winfocus.front()
    rows = _page_links(handle)
    if not rows:
        return res.failed("Windows showed me no links on this page. Use pc_look and click by name.", "not_found", say="I could not read the page's links.")
    if address_has:
        rows = [r for r in rows if address_has.casefold() in r["url"].casefold()] or []
    words = _plain(name).split()
    if words:
        rows = [r for r in rows if all(w in _plain(r["name"] + " " + r["url"]) for w in words)]
        exact = [r for r in rows if _plain(r["name"]) == " ".join(words)]
        rows = exact[:1] or rows
    if not rows:
        return res.failed("No link on this page matches that. Call pc_open_link with nothing to see them all.", "not_found", say="I could not find that link.")
    number = int(number or 0)
    here = (uia.links(handle) or {}).get("url")
    # WHY: "number 1" of a list nobody has seen is the site's own logo, and he said the newest video was open (29 December)
    if (not number and not (words and len(rows) == 1)) or (number and not words and not address_has and _read[0] != here):
        _read[0] = here
        return res.ok(f"The page's links:\n{_listed(rows)}\nCall pc_open_link again with the number. To count only one kind, give "
                      "address_has too: a piece their addresses share, like 'watch' for videos.", "read the links", say="I read the page's links.")
    if number > len(rows) or number < 0:
        return res.failed(f"There are only {len(rows)} such links.\n{_listed(rows)}", "not_found", say="I could not find that link.")
    link = rows[number - 1] if number else rows[0]
    if len(link["name"].split()) <= 5 and (risk := myrules.asks_for(link["name"])):
        return res.refused(f"'{link['name'][:60]}' would {risk}: use pc_look and pc_click on it, which asks first.", "asks_first",
                           say="That one needs your yes, so I did not open it.")
    before = _front()
    title, named = _there(handle, link, before) if uia.follow(handle, link["i"]) else ("", False)
    if not named:
        # one other way: its address. WHY also when the address was already right: a click inside a page can leave the
        # old or a bare title (YouTube shows just "YouTube"), and a fresh load names the page
        from . import apps
        if apps._start_browser(link["url"]):
            title = _there(winfocus.front(), link, before)[0] or title
    if title:
        line = f"Opened {link['name'][:80]}."
        return res.ok(f"Opened the link '{link['name'][:100]}'. The page in front is '{title[:100]}'. It may still be loading: do not say that "
                      "anything is playing unless you know it.", "the page in front is the chosen one", say=line)
    now = _front()[:80]
    return res.unconfirmed(f"I tried two ways to open '{link['name'][:80]}', but the page in front is '{now}'. Do not say it is open.", "not_there",
                           say=f"I could not open it. What is open is {now}.")
