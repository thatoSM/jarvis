"""What you copied: read it when you ask, and keep a short history on this PC (data/clipboard-history.jsonl).

A copy that looks secret is never stored and never given to a model. Four checks, any one is enough:
the app asked clipboard histories to skip it (password managers do), it came from a password manager,
it came from a window showing a secret file (.env, keys), or the text itself looks like a key or password."""
import hashlib
import json
import re
import sys
import threading
import time

from . import config, fileguard, paste, sight

MAX_ITEMS = 50
MAX_CHARS = 6000
KEEP_SECONDS = 24 * 3600
# Windows apps add one of these formats to say "do not keep this copy"
SKIP_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")
NO_HISTORY_FLAG = "CanIncludeInClipboardHistory"  # holds a number: 0 = keep out of history
MANAGERS = ("keepass", "1password", "bitwarden", "lastpass", "dashlane", "keeper", "nordpass", "protonpass", "proton pass", "enpass", "roboform")

_KEYS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAIza[0-9A-Za-z_-]{30,}|\b(?:sk|gsk|hf|rk)[-_][A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|"
    r"\bgithub_pat_\w{20,}|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|\b[a-z]+://[^/\s:@]+:[^/\s@]+@")
# a line such as GEMINI_API_KEY=abc or password: abc
_SECRET_LINE = re.compile(r"(?im)^\s*(?:export\s+)?[\"']?[\w.-]*(?:key|token|secret|passw(?:or)?d|pwd|passcode|\bpin)[\w.-]*[\"']?\s*[=:]\s*\S")
_ENV_LINE = re.compile(r"(?m)^\s*(?:export\s+)?[A-Z][A-Z0-9_]{2,}=\S")

_lock = threading.Lock()
_skipped = set()  # hashes of secret copies, so the same text put back later without its mark is still refused
_thread = None


def path():
    return config.DATA_DIR / "clipboard-history.jsonl"


def enabled() -> bool:
    return config.CLIPBOARD_HISTORY


def _looks_like_password(text: str) -> bool:
    if not 8 <= len(text) <= 128 or re.search(r"\s|://|\\|^[\w.+-]+@[\w-]+\.\w+$", text):
        return False
    kinds = sum(bool(re.search(p, text)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9_.\-/:]"))
    return kinds >= 3


def secret_reason(text: str, formats=(), app: str = "", title: str = ""):
    """Why this copy must not be kept or read, or None."""
    if any(f in formats for f in SKIP_FORMATS) or NO_HISTORY_FLAG + "=0" in formats:
        return "the app that copied it asked for it not to be kept"
    low = f"{app} {title}".lower()
    if any(m in low for m in MANAGERS):
        return "it came from a password manager"
    if fileguard.secret_title(title):
        return "it came from a secret file"
    text = (text or "").strip()
    if _KEYS.search(text) or _SECRET_LINE.search(text) or len(_ENV_LINE.findall(text)) >= 2 or _looks_like_password(text):
        return "it looks like a password, a key or a .env file"
    return None


def _digest(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8", "replace")).hexdigest()


def items(now=None) -> list:
    """Oldest first, without the ones older than a day."""
    now = time.time() if now is None else now
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    out = []
    for line in lines:
        try:
            item = json.loads(line)
            if now - item["time"] < KEEP_SECONDS and isinstance(item["text"], str):
                out.append(item)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _save(kept):
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in kept), encoding="utf-8")


def check(clip):
    """clip = (text, formats, app, title). Returns (text, why it is secret or None)."""
    text, formats, app, title = clip
    reason = secret_reason(text, formats, app, title)
    if reason:
        _skipped.add(_digest(text))
    elif text and _digest(text) in _skipped:
        reason = "it was marked as secret when you copied it"
    return text, reason


def add(clip, now=None) -> bool:
    """Keep one copy, unless it is empty, secret or the same as the last one. True when stored."""
    now = time.time() if now is None else now
    text, reason = check(clip)
    if reason or not text.strip() or not enabled():
        return False
    text = text[:MAX_CHARS]
    with _lock:
        kept = items(now)
        if kept and kept[-1]["text"] == text:
            return False
        try:
            _save((kept + [{"time": now, "text": text}])[-MAX_ITEMS:])
        except OSError:
            return False
    return True


# ---- Windows ----

def _app_name(hwnd) -> str:
    """The .exe that owns a window, e.g. "keepassxc.exe"."""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value) if pid.value else None  # QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size))
        return buffer.value.rsplit("\\", 1)[-1] if ok else ""
    finally:
        kernel32.CloseHandle(process)


def current():
    """(text, formats, app, title) of the clipboard now, or None (not Windows, or it could not be opened)."""
    if not paste.ready():
        return None
    ctypes, user32, kernel32 = paste._api()
    from ctypes import wintypes
    user32.GetClipboardOwner.restype = user32.GetForegroundWindow.restype = wintypes.HWND
    title = sight.foreground_title()
    apps = " ".join(_app_name(h) for h in (user32.GetClipboardOwner(), user32.GetForegroundWindow()) if h)
    if not paste._open(user32):
        return None
    try:
        def data(fmt):
            handle = user32.GetClipboardData(fmt)
            length = kernel32.GlobalSize(handle) if handle else 0
            pointer = kernel32.GlobalLock(handle) if length else None
            if not pointer:
                return b""
            try:
                return ctypes.string_at(pointer, min(length, 400_000))
            finally:
                kernel32.GlobalUnlock(handle)

        formats = [n for n in SKIP_FORMATS if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(n))]
        flag = user32.RegisterClipboardFormatW(NO_HISTORY_FLAG)
        if user32.IsClipboardFormatAvailable(flag) and not any(data(flag)[:4]):
            formats.append(NO_HISTORY_FLAG + "=0")
        text = data(paste.CF_UNICODETEXT).decode("utf-16-le", "replace").split("\0", 1)[0].replace("\r\n", "\n")
        return text, formats, apps, title
    finally:
        user32.CloseClipboard()


def put(text: str) -> bool:
    """Put text on the clipboard for you to paste. Unlike paste.put_text it is a normal copy (Win+V keeps it)."""
    if not paste.ready():
        return False
    ctypes, user32, kernel32 = paste._api()
    if not paste._open(user32):
        return False
    try:
        user32.EmptyClipboard()
        return paste._put(ctypes, user32, kernel32, paste.CF_UNICODETEXT, text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0")
    finally:
        user32.CloseClipboard()


def watch_once(last, count, read):
    """Store the clipboard when its change number moved. Returns the number now seen."""
    now = count()
    if now == last:
        return last
    clip = read()
    if clip is None:
        return last  # another program had it open: try again next time
    add(clip)
    return now


def _watch():
    from . import winapi
    last = winapi.clipboard_count()  # what was there before Jarvis started is not recorded: its source is unknown
    while True:
        time.sleep(0.5)
        try:
            last = watch_once(last, winapi.clipboard_count, current)
        except Exception as err:
            print(f"(Clipboard history: {type(err).__name__})")
            time.sleep(30)


def start() -> None:
    global _thread
    if _thread is None and enabled() and sys.platform == "win32" and not config.UNDER_TEST:
        _thread = threading.Thread(target=_watch, daemon=True, name="clipboard-history")
        _thread.start()
