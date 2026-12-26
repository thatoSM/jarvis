"""Playwright lives in one thread of its own (it may not be shared between threads); everything else hands it work.

Two kinds of window:
  visible  Edge with Jarvis's OWN profile (data\\edge-profile). Your browser and your tabs are a different program to it.
  hidden   headless, a fresh empty profile (not signed in anywhere) that may only READ: anything that would send data is cut off.
           It is used to rehearse, to research and to retry failed jobs overnight."""
import atexit
import contextlib
import queue
import threading
import time
from concurrent.futures import Future

from .. import config
from . import js

READ_METHODS = {"GET", "HEAD", "OPTIONS"}
_jobs: "queue.Queue" = queue.Queue()
_thread = None
_lock = threading.Lock()
_play = None
_sessions = {}  # "visible" or "hidden-N" -> Session
_local = threading.local()


def _loop():
    while True:
        try:
            item = _jobs.get(timeout=0.2)
        except queue.Empty:
            # WHY: Playwright only handles page events (dialogs, new tabs, "watch me") while one of its calls is running
            session = _sessions.get("visible")
            if session is not None:
                try:
                    session.page.wait_for_timeout(20)
                except Exception:
                    pass
            continue
        fn, future = item
        try:
            future.set_result(fn())
        except BaseException as err:
            future.set_exception(err)


def run(fn, timeout: float = 60.0):
    """Run `fn` on the browser's thread and return what it returns."""
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, daemon=True, name="jarvis-browser")
            _thread.start()
    if threading.current_thread() is _thread:
        return fn()
    future = Future()
    _jobs.put((fn, future))
    return future.result(timeout)


def _playwright():
    global _play
    if _play is None:
        from playwright.sync_api import sync_playwright
        _play = sync_playwright().start()
    return _play


class StartError(RuntimeError):
    """No browser would start. The message is fit to say out loud."""


def _launch(launcher, **options):
    """The browser you chose (Edge, on every Windows PC, unless .env says otherwise), else Chrome, else Playwright's own Chromium if it is there. No download."""
    errors = []
    for channel in dict.fromkeys([config.BROWSER_CHANNEL, "msedge", "chrome", None]):
        try:
            # WHY: Playwright adds --no-sandbox unless told not to, so a bad web page could reach the PC. Never retry without it.
            return launcher(**({"channel": channel} if channel else {}), **options, chromium_sandbox=True)
        except Exception as err:
            errors.append(str(err).split("\n", 1)[0])
    raise StartError(f"I could not start a browser with its security sandbox on, and I will not run it without. {errors[0][:200]}")


class Session:
    """One window. Only used on the browser thread."""

    def __init__(self, hidden: bool):
        self.hidden, self.browser = hidden, None
        self.beside = []  # tabs opened next to a page you meant
        play = _playwright()
        if hidden:
            self.browser = _launch(play.chromium.launch, headless=True)
            self.context = self.browser.new_context(service_workers="block", accept_downloads=False)
            self.context.route("**/*", self._only_read)
            if hasattr(self.context, "route_web_socket"):
                self.context.route_web_socket("**", lambda socket: socket.close())
        else:
            def with_profile(**options):  # one profile per browser: Edge and Chrome damage each other's
                folder = config.DATA_DIR / ("edge-profile" if options.get("channel") == "msedge" else "chrome-profile")
                folder.mkdir(parents=True, exist_ok=True)
                return play.chromium.launch_persistent_context(user_data_dir=str(folder), **options)
            self.context = _launch(with_profile, headless=config.BROWSER_HEADLESS,
                                   no_viewport=not config.BROWSER_HEADLESS, accept_downloads=False)
        self.context.set_default_timeout(8000)
        self._page = self.context.pages[0] if self.context.pages else self.context.new_page()
        if not hidden and not config.BROWSER_HEADLESS:
            self._maximise()
        self.context.on("page", self._opened)  # a link that opens a new tab: follow it, it is still Jarvis's window
        self.closed = False
        self.context.on("close", lambda _c: setattr(self, "closed", True))

    def _maximise(self):
        """A narrow window folds search boxes and menus away."""
        with contextlib.suppress(Exception):
            cdp = self.context.new_cdp_session(self._page)
            window = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": window, "bounds": {"windowState": "maximized"}})
            cdp.detach()

    def _opened(self, page):
        self._page = page

    @staticmethod
    def _only_read(route):
        route.continue_() if route.request.method in READ_METHODS else route.abort()

    @property
    def page(self):
        if self._page.is_closed():
            open_pages = [p for p in self.context.pages if not p.is_closed()]
            self._page = open_pages[-1] if open_pages else self.context.new_page()
        return self._page

    def close(self):
        for thing in (self.context, self.browser):
            with contextlib.suppress(Exception):
                if thing is not None:
                    thing.close()


def current() -> str:
    """Which window this thread's browser tools act on."""
    return getattr(_local, "name", "visible")


def is_hidden() -> bool:
    return current() != "visible"


def _session(name: str) -> Session:
    found = _sessions.get(name)
    if found is not None and not found.closed:
        try:
            found.page.title()
            return found
        except Exception:
            found.close()
    _sessions[name] = Session(hidden=name != "visible")
    return _sessions[name]


def on_page(fn, timeout: float = 60.0):
    """fn(page) on the browser thread, for this caller's window."""
    name = current()
    return run(lambda: fn(_session(name).page), timeout)


def context_of(name: str = "visible"):
    """The window's context (browser thread only)."""
    return _session(name).context


def open_beside(url: str, names) -> str | None:
    """Open url as a new tab in Jarvis's window, next to the page you meant. `names`: words you used for that page
    (none = "next to it"). Returns that page's title, or None when the window does not hold such a page."""
    if _thread is None:
        return None  # no window yet: nothing to be next to

    def job():
        session = _sessions.get("visible")
        if session is None or session.closed:
            return None
        pages = [p for p in session.context.pages if not p.is_closed() and p.url.startswith("http")]
        if not names:
            pages = [p for p in pages if p not in session.beside]  # "it" is the page you were reading, not a tab just added
        meant = next((p for p in reversed(pages) if not names or any(n in f"{p.title()} {p.url}".lower() for n in names)), None)
        if meant is None:
            return None
        title = meant.title() or meant.url
        tab = session.context.new_page()
        try:
            tab.goto(url, wait_until="commit", timeout=15000)
        except Exception:
            tab.close()
            raise
        session.beside.append(tab)
        tab.bring_to_front()
        return title

    return run(job, 25)


def close(name: str) -> None:
    def job():
        found = _sessions.pop(name, None)
        if found is not None:
            found.close()
    if _thread is not None:
        run(job)


@contextlib.contextmanager
def hidden(name: str = "hidden-1"):
    """Everything this thread does with the browser inside here happens in a read-only window nobody sees."""
    before = current()
    _local.name = name
    try:
        yield
    finally:
        _local.name = before
        close(name)


def shutdown() -> None:
    global _play

    def job():
        global _play
        for name in list(_sessions):
            _sessions.pop(name).close()
        if _play is not None:
            with contextlib.suppress(Exception):
                _play.stop()
            _play = None
    if _thread is not None and _thread.is_alive():
        with contextlib.suppress(Exception):
            run(job, 10)


atexit.register(shutdown)


# ---------- reading a page ----------
def snapshot(page) -> dict:
    """Elements of the page and of its frames, each with a number to click it by."""
    out = {"url": page.url, "title": page.title(), "elements": [], "headings": [], "text": ""}
    for index, frame in enumerate(page.frames[:8]):
        try:
            seen = frame.evaluate(js.SNAPSHOT, len(out["elements"]) + 1)
        except Exception:
            continue  # a frame that is loading or forbidden
        for element in seen["elements"]:
            element["frame"] = index
        out["elements"] += seen["elements"]
        out["headings"] += seen["headings"]
        out["text"] += ("\n" if out["text"] else "") + seen["text"]
    return out


def locator(page, element):
    return page.frames[element["frame"]].locator(f'[data-jarvis="{element["n"]}"]')


def settle(page, seconds: float = 9.5) -> None:
    """Wait until the page has loaded and stopped changing for a moment, `seconds` at most."""
    by = time.monotonic() + seconds
    for state, longest in (("domcontentloaded", 8.0), ("networkidle", 1.5)):
        with contextlib.suppress(Exception):  # WHY never 0: Playwright reads it as "wait for ever"
            page.wait_for_load_state(state, timeout=max(1.0, min(longest, by - time.monotonic()) * 1000))
