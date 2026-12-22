"""StudyStash search: asks the user's StudyStash web app (FastAPI on Render) for matching
items, and falls back to the local notes if the server can't be reached.
Uses only the standard library (urllib), so there is nothing new to install."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .. import result as res
from .notes import search_notes

# Render's free tier sleeps when idle, so the first call can take ~30-60 s to wake it.
# Short first try (so a healthy server answers fast), then longer retries.
TIMEOUTS = (8, 30, 60)
_token = None  # access token cached after a login (StudyStash tokens last only 15 min)


class _AuthError(Exception):
    pass


class _Unreachable(Exception):
    pass


def _settings():
    # Read at call time (not import time) so .env edits and tests take effect
    return {k: os.getenv(k, "").strip() for k in
            ("STUDYSTASH_URL", "STUDYSTASH_TOKEN", "STUDYSTASH_EMAIL", "STUDYSTASH_PASSWORD")}


def _open(req: urllib.request.Request, timeout: float) -> dict:
    """The only function that touches the network (tests replace it)."""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call(req: urllib.request.Request, timeout: float) -> dict:
    """One HTTP call, with errors sorted into 'bad token' and 'server not reachable'."""
    try:
        return _open(req, timeout)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise _AuthError() from e
        raise _Unreachable(f"HTTP {e.code}") from e  # 5xx (e.g. Render still booting), 404...
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise _Unreachable(str(e)) from e


def _login(base: str, email: str, password: str, timeout: float) -> str:
    body = urllib.parse.urlencode({"username": email, "password": password}).encode()
    req = urllib.request.Request(f"{base}/api/auth/login", data=body, method="POST")
    return _call(req, timeout)["access_token"]


def _search(base: str, query: str, token: str, timeout: float) -> dict:
    url = f"{base}/api/items?" + urllib.parse.urlencode({"q": query})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return _call(req, timeout)


def _format(items: list) -> str:
    if not items:
        return res.ok("StudyStash has no items matching that.", "asked StudyStash")
    lines = []
    for it in items[:10]:
        text = (it.get("snippet") or it.get("excerpt") or "").replace("\n", " ")
        lines.append(f"[{it.get('type', 'item')}] {it.get('title', 'Untitled')}" + (f": {text}" if text else ""))
    return res.ok("\n".join(lines), "asked StudyStash")


def _fallback(query: str, why: str) -> str:
    return res.partial(f"(StudyStash unavailable: {why}. Showing your local notes instead, searched offline.)\n{search_notes(query)}", "studystash_unavailable",
                       "your local notes only", say="StudyStash is not available, so I searched your local notes.")


def _try(base: str, query: str, token: str, timeout: float) -> dict:
    """Search once; on a rejected token, log in again (if email/password are set) and retry."""
    global _token
    try:
        return _search(base, query, token, timeout)
    except _AuthError:
        s = _settings()
        if not (s["STUDYSTASH_EMAIL"] and s["STUDYSTASH_PASSWORD"]):
            raise
        _token = _login(base, s["STUDYSTASH_EMAIL"], s["STUDYSTASH_PASSWORD"], timeout)
        return _search(base, query, _token, timeout)


def search_studystash(query: str) -> str:
    """Search the user's StudyStash library (notes, articles, PDFs, videos) for a word or phrase."""
    global _token
    s = _settings()
    base = s["STUDYSTASH_URL"].rstrip("/")
    if not base:
        return _fallback(query, "STUDYSTASH_URL is not set in .env")
    token = _token or s["STUDYSTASH_TOKEN"]
    if not token and not (s["STUDYSTASH_EMAIL"] and s["STUDYSTASH_PASSWORD"]):
        return _fallback(query, "no token in .env")
    why = "unknown"
    for attempt, timeout in enumerate(TIMEOUTS):
        if attempt:
            print("waking StudyStash…", flush=True)
        try:
            if not token:  # email + password only: log in first
                token = _token = _login(base, s["STUDYSTASH_EMAIL"], s["STUDYSTASH_PASSWORD"], timeout)
            return _format(_try(base, query, token, timeout).get("items", []))
        except _AuthError:
            return _fallback(query, "StudyStash rejected the login/token")  # retrying can't fix this
        except _Unreachable as e:
            why = str(e)
    return _fallback(query, f"server not responding ({why})")
