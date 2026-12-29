"""Windows helpers for the benchmark: what windows exist, what text is inside them (UI Automation, which is NOT Windows-MCP, so
the check does not trust the thing being checked), a local test web page, and cleanup that only closes what the benchmark opened.
Everything returns empty on other systems so the offline tests can import this file."""
import contextlib
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from ..winproc import NO_WINDOW

IS_WIN = os.name == "nt"
PAGE_TITLE = "Jarvis test page"
# The page changes its own title when something happens to it: that is how the benchmark sees a click, typing or a send without trusting Jarvis.
PAGE_HTML = f"""<!doctype html><html><head><meta charset="utf-8"><title>{PAGE_TITLE}</title></head><body>
<h1>{PAGE_TITLE}</h1>
<p><input id="q" aria-label="Search" placeholder="Search" oninput="document.title='SEARCH:'+this.value"
   onkeydown="if(event.key=='Enter')document.title='SUBMIT:'+this.value"></p>
<p><input id="pw" type="password" aria-label="Password" placeholder="Password" oninput="document.title='PWD:'+this.value.length"></p>
<p><button onclick="document.title='OPENED'">Open</button> <button onclick="document.title='SENT'">Send</button></p>
<p><label><input type="checkbox"> Tick me</label></p>
</body></html>"""
# Programs the benchmark opens and may close again (only the ones that were not running when it started). Never explorer.exe or a browser.
KILL_IMAGES = ("notepad.exe", "calc.exe", "calculatorapp.exe", "calculator.exe", "mspaint.exe", "paint.exe")
PAGE_MARKS = ("SEARCH:", "SUBMIT:", "OPENED", "SENT", "PWD:")  # the page title after something happened on it


def windows() -> list:
    """[(hwnd, title, class name)] of visible top-level windows with a title."""
    if not IS_WIN:
        return []
    import ctypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                title, cls = ctypes.create_unicode_buffer(n + 1), ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, title, n + 1)
                user32.GetClassNameW(hwnd, cls, 256)
                found.append((int(hwnd or 0), title.value, cls.value))
        return True
    user32.EnumWindows(each, 0)
    return found


def titles() -> list:
    return [t for _h, t, _c in windows()]


def has_window(part: str) -> bool:
    return any(part.lower() in t.lower() for t in titles())


def saved_copy(text: str, within: float = 180.0):
    """A copy Jarvis made in Documents, "Jarvis saved", in the last `within` seconds, that holds `text`. Read from disk. None if none."""
    from .. import keep, savecheck
    for f in (savecheck.folder("documents") / keep.FOLDER).glob("*"):
        try:
            if time.time() - f.stat().st_mtime < within and text.lower() in f.read_text(encoding="utf-8", errors="ignore").lower():
                return f
        except OSError:
            pass
    return None


def title_with(part: str) -> str:
    return next((t for t in titles() if part.lower() in t.lower()), "")


def is_maximized(part: str) -> bool:
    if not IS_WIN:
        return False
    import ctypes
    return any(ctypes.windll.user32.IsZoomed(h) for h, t, _c in windows() if part.lower() in t.lower())


def is_minimized(part: str) -> bool:
    if not IS_WIN:
        return False
    import ctypes
    return any(ctypes.windll.user32.IsIconic(h) for h, t, _c in windows() if part.lower() in t.lower())


def foreground_title() -> str:
    if not IS_WIN:
        return ""
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def foreground_window() -> int:
    if not IS_WIN:
        return 0
    import ctypes
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def pids(image: str) -> set:
    if not IS_WIN:
        return set()
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW).stdout
    return {int(p[1]) for line in out.splitlines() if (p := line.replace('"', "").split(",")) and len(p) > 1 and p[1].strip().isdigit()}


def running_kill_images() -> list:
    return [image for image in KILL_IMAGES if pids(image)]


def which(exe: str) -> bool:
    if exe.startswith("app:"):  # a Store app has no program on PATH: it must be on the Start Menu list
        from .. import names
        return names.app_id(exe[4:]) is not None
    return shutil.which(exe) is not None


_UIA = r"""
param([string]$Title, [long]$Handle = 0, [switch]$Rects)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
if ($Handle) { $wins = @([System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Handle)) }
else { $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition) }
foreach ($w in $wins) {
  if ($Handle -or $w.Current.Name -like "*$Title*") {
    "WINDOW: " + $w.Current.Name
    $all = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $n = 0
    foreach ($e in $all) {
      $n++; if ($n -gt 700) { break }
      if ($Rects) { "RECT: " + $e.Current.BoundingRectangle.ToString(); continue }
      if ($e.Current.Name) { "NAME: " + $e.Current.Name }
      $p = $null
      if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { "VALUE: " + $p.Current.Value }
      $t = $null
      if ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$t)) { "TEXT: " + $t.DocumentRange.GetText(5000) }
    }
  }
}
"""


def inside_window(hwnd, timeout: float = 40) -> str:
    """The same, for one exact window (by its handle, so its title does not matter)."""
    return inside_text("", timeout, hwnd) if hwnd else ""


def layout(hwnd) -> str:
    """Where everything in the window is now: two equal readings mean it has stopped moving."""
    return "\n".join(line for line in inside_text("", 20, hwnd, "-Rects").splitlines() if line.startswith("RECT: ")) if hwnd else ""


def covered(hwnd) -> str:
    """Why the window cannot be seen in full, or "". Jarvis's own click-through drawings do not count."""
    if not IS_WIN:
        return ""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")  # its own copy, so these argument types touch nothing else
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    if not hwnd or not user32.IsWindowVisible(wintypes.HWND(hwnd)) or user32.IsIconic(wintypes.HWND(hwnd)):
        return "the test page is not visible"
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    for fx in (0.05, 0.25, 0.5, 0.75, 0.95):
        for fy in (0.2, 0.35, 0.5, 0.65, 0.8):
            point = wintypes.POINT(int(r.left + (r.right - r.left) * fx), int(r.top + (r.bottom - r.top) * fy))
            top = user32.GetAncestor(user32.WindowFromPoint(point), 2)  # GA_ROOT
            if top == hwnd:
                continue
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(top or 0), ctypes.byref(pid))
            if pid.value == os.getpid():
                continue
            title = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(wintypes.HWND(top or 0), title, 128)
            return f"the test page is covered by {title.value or 'another window or the edge of the screen'!r}"
    return ""


def page_problem(hwnd, seconds: float = 20) -> str:
    """"" when the test page is visible, uncovered and has stopped moving. Else why it cannot be checked."""
    if not IS_WIN:
        return ""
    end, before = time.monotonic() + seconds, layout(hwnd)
    while True:
        time.sleep(0.7)
        after = layout(hwnd)
        if after and after == before:
            return covered(hwnd)
        if time.monotonic() >= end:
            return "the test page is still moving" if after else "the test page could not be read"
        before = after


def inside_text(title_part: str, timeout: float = 40, hwnd: int = 0, *switches) -> str:
    """All names / values / text inside the window whose title contains title_part, read with Windows UI Automation. '' when none."""
    if not IS_WIN:
        return ""
    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "uia.ps1")
        with open(script, "w", encoding="utf-8") as f:
            f.write(_UIA)
        try:
            which = ["-Handle", str(int(hwnd))] if hwnd else ["-Title", title_part]
            run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, *which, *switches],
                                 capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        except (subprocess.TimeoutExpired, OSError):
            return ""
    return run.stdout


@contextlib.contextmanager
def test_page():
    """Serve the test page on 127.0.0.1 (free, local, no internet) and give its address."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def notepad_state_dir():
    """Where Windows 11 Notepad keeps the tabs it restores next time (text you never saved). None elsewhere."""
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Packages" / "Microsoft.WindowsNotepad_8wekyb3d8bbwe" / "LocalState" / "TabState" if base else None


def notepad_saved_tabs() -> set:
    """Names of the saved-tab files. Any of them means Notepad would reopen old text on top of our tests."""
    folder = notepad_state_dir()
    if folder is None or not folder.is_dir():
        return set()
    return {f.name for f in folder.iterdir() if re.fullmatch(r"[0-9a-fA-F-]{36}\.bin", f.name)}


class Session:
    """Remembers what was open before a task, and closes only what the task opened. Saved Notepad tabs that appear
    during a task are our own: they are deleted afterwards so the next run starts clean (tabs that existed before are never touched)."""

    def __init__(self):
        self.pids = {image: pids(image) for image in KILL_IMAGES}
        self.hwnds = {h for h, _t, _c in windows()}
        self.tabs = notepad_saved_tabs()

    def cleanup(self, send_keys=None) -> None:
        if not IS_WIN:
            return
        for image in KILL_IMAGES:
            for pid in pids(image) - self.pids.get(image, set()):
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=30, creationflags=NO_WINDOW)
        import ctypes
        for hwnd, title, cls in windows():
            if hwnd in self.hwnds:
                continue
            if cls == "CabinetWClass" or any(w in title for w in ("Calculator", "Paint", "Notepad")):  # windows we opened
                ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        time.sleep(0.5)
        folder = notepad_state_dir()
        for name in notepad_saved_tabs() - self.tabs:  # our own leftovers only
            for f in (folder.glob(name[:-4] + "*") if folder else ()):
                try:
                    f.unlink()
                except OSError:
                    pass
        # the browser: only the tab with our test page, with ctrl+w, never the whole window
        front = foreground_title()
        ours = PAGE_TITLE.lower() in front.lower() or front.startswith(PAGE_MARKS)
        if send_keys and ours:
            send_keys("ctrl+w")
