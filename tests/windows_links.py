"""pc_open_link on real Windows and real Edge, with no model: saved pages first, then a real channel page.

    python tests/windows_links.py"""
import functools
import http.server
import re
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis import config, sight, uia, winfocus  # noqa: E402
from jarvis import result as res  # noqa: E402
from jarvis.tools import apps, links  # noqa: E402

config.PC_CONTROL = True


def serve(folder) -> str:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def show(address):
    assert apps._start_browser(address), "Edge would not start"
    time.sleep(6)
    winfocus.focus(winfocus.is_browser)  # a test runner's browser can open behind its console
    time.sleep(2)
    print("windows:", [t[:60] for _h, t in winfocus.windows()], flush=True)
    print("in front:", sight.foreground_title()[:90], flush=True)


def arrived(good) -> str:
    """The front title, waited for up to 20 s as the real-use judge does."""
    end = time.monotonic() + 20
    while not good(sight.foreground_title()) and time.monotonic() < end:
        time.sleep(0.5)
    return sight.foreground_title()


def check(label, done, want):
    done = res.of(done)
    title = arrived(lambda t: want.lower() in t.lower())
    good = done.status == res.OK and want.lower() in title.lower()
    print(f"{'PASS' if good else 'FAIL'}  {label}: {done.status}; in front {title[:80]!r}; {str(done)[:160]}", flush=True)
    return good


def saved_pages() -> list:
    folder = tempfile.mkdtemp()
    names = ("Newest film about otters", "Older film about bridges", "Oldest film about kites")
    rows = "".join(f'<p><a href="watch{i}.html"><img alt="" width="80" height="40"></a> <a href="watch{i}.html">{n}</a></p>' for i, n in enumerate(names))
    Path(folder, "list.html").write_text(f"<title>The channel list</title><a href='list.html'>Home</a>{rows}", encoding="utf-8")
    for i, name in enumerate(names):
        Path(folder, f"watch{i}.html").write_text(f"<title>{name} - Films</title><h1>{name}</h1>", encoding="utf-8")
    base = serve(folder)
    show(base + "/list.html")
    first = check("saved page, first in the list", links.pc_open_link(number=1, address_has="watch"), names[0])
    show(base + "/list.html")
    second = check("saved page, by name", links.pc_open_link(name="bridges"), names[1])
    show(base + "/list.html")
    links._read[0] = None
    listed = res.of(links.pc_open_link(number=1))  # a bare number first gets the list, and nothing opens
    held = listed.status != res.OK and "NOT OPENED YET" in str(listed) and "The channel list" in sight.foreground_title()
    print(f"{'PASS' if held else 'FAIL'}  saved page, bare number: {listed.status}; {str(listed)[:60]}", flush=True)
    return [first, second, held, check("saved page, the same call again", links.pc_open_link(number=2), names[0])]


def swapped_page() -> list:
    """A page that changes its address without loading a new one and keeps a general title, as video sites do."""
    folder = tempfile.mkdtemp()
    script = "<script>function go(a){history.pushState({},'',a.getAttribute('href'));document.body.innerHTML='<h1>Now here</h1>';return false}</script>"
    Path(folder, "feed.html").write_text(f"<title>Films</title>{script}<a href='clip1.html' onclick='return go(this)'>Harbour at night</a> "
                                         "<a href='clip2.html' onclick='return go(this)'>Snow on the pass</a>", encoding="utf-8")
    base = serve(folder)
    show(base + "/feed.html")
    before = sight.foreground_title()
    done = res.of(links.pc_open_link(name="harbour"))
    here = (uia.links(winfocus.front()) or {}).get("url") or ""
    good = done.status == res.OK and here.endswith("clip1.html") and sight.foreground_title() == before  # no second tab
    print(f"{'PASS' if good else 'FAIL'}  swapped address, general title: {done.status}; address {here!r}; in front {sight.foreground_title()[:60]!r}; {str(done)[:160]}", flush=True)
    return [good]


def real_page(channel="Sidemen") -> list:
    plain = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    page = urllib.request.urlopen(f"https://www.youtube.com/@{channel}", timeout=20).read().decode("utf-8", "replace")
    ident = re.search(r'(?:channel_id=|"channelId":"|"externalId":")(UC[\w-]{22})', page)[1]
    feed = urllib.request.urlopen(f"https://www.youtube.com/feeds/videos.xml?channel_id={ident}", timeout=20).read().decode("utf-8")
    newest = [t.replace("&amp;", "&") for t in re.findall(r"<entry>.*?<title>(.*?)</title>", feed, re.S)][:3]
    show(f"https://www.youtube.com/@{channel}/videos")
    done = res.of(links.pc_open_link(number=1, address_has="watch"))
    title = arrived(lambda got: any(plain(t)[:25] in plain(got) for t in newest))
    ids = re.findall(r"<yt:videoId>([\w-]{11})</yt:videoId>", feed)[:3]
    here = str((uia.links(winfocus.front()) or {}).get("url") or "")
    text = " ".join(str(uia.page_text(winfocus.front()) or "").split())
    right = done.status == res.OK and any(i in here for i in ids)
    if right and re.search(r"sign in to confirm|not a (ro)?bot", text, re.I):
        # WHY neither: the right address, but YouTube shows this machine a sign-in wall. It is not a pass, and not the code's fault
        print(f"NOT TESTED  real channel page: this machine was refused by YouTube (address {here!r}; page: {text[:300]!r})", flush=True)
        return []
    print(f"{'PASS' if right else 'FAIL'}  real channel page, newest video: {done.status}; in front {title[:80]!r}; address {here!r}; "
          f"newest {newest[:1]} {ids}; page: {text[:300]!r}", flush=True)
    return [right]


if __name__ == "__main__":
    results = saved_pages() + swapped_page() + real_page()
    sys.exit(0 if all(results) else 1)
