"""10 apps and websites Jarvis has NO special code for, 3 tasks each:  .\\run.ps1 -Mode realtest -Unseen
If one fails, fix the general way (tools/pc.py, pc_use), never add code for that one app."""
from ..pcbench import env
from .cases import Case, app, closed, front, inside, maximized, minimized, says, window


def site(url):
    def setup(world):
        world.site(url)
    return setup


def _app(ident, title, command, say_open, third, needs):
    """Open it, maximise it, then one task of its own."""
    return [Case(f"{ident}_open", say_open, window(title), needs=needs, opens=(title,)),
            Case(f"{ident}_max", "Maximise this window." if ident == "rdp" else f"Maximise {title}.", maximized(title), app(command, title),
                 needs=needs, opens=(title,)),
            Case(f"{ident}_task", third[0], third[1], app(command, title), needs=needs, opens=(title,))]


def _site(ident, url, *tasks):
    return [Case(f"{ident}_{n}", say, check, site(url)) for n, (say, check) in enumerate(tasks, 1)]


UNSEEN = [
    *_app("sysinfo", "System Information", "msinfo32", "Open System Information.",
          ("Close System Information.", closed("System Information")), ("msinfo32",)),
    *_app("dxdiag", "DirectX Diagnostic Tool", "dxdiag", "Open the DirectX Diagnostic Tool.",
          ("Click the Display tab.", inside("DirectX Diagnostic Tool", "chip type")), ("dxdiag",)),
    *_app("recorder", "Sound Recorder", "ms-callrecording:", "Open Sound Recorder.",
          ("Minimize Sound Recorder.", minimized("Sound Recorder")), ("app:Sound Recorder",)),
    *_app("photos", "Photos", "ms-photos:", "Open the Photos app.", ("Close the Photos app.", closed("Photos")), ("app:Photos",)),
    *_app("rdp", "Remote Desktop Connection", "mstsc", "Open Remote Desktop Connection.",
          ("Type localpc in the computer box.", inside("Remote Desktop Connection", "localpc")), ("mstsc",)),
    *_site("python", "https://docs.python.org/3/",
           ("What is the title of this page?", says(r"python")), ("Click the Tutorial link.", front("Tutorial")),
           ("Scroll down and tell me what you see.", says(r"python|tutorial|section|library|reference"))),
    *_site("mdn", "https://developer.mozilla.org/en-US/",
           ("What is the title of this page?", says(r"mdn|mozilla")), ("Search this site for flexbox.", front("flex")),
           ("What does this page say?", says(r"mdn|web|css|html|javascript"))),
    *_site("duck", "https://duckduckgo.com/",
           ("Type weather Sebokeng in the search box and press enter.", front("weather")),
           ("What is the title of this page?", says(r"duck")), ("Open a new tab.", front("New"))),
    *_site("clock", "https://www.timeanddate.com/",
           ("What is the title of this page?", says(r"time|date")), ("Click World Clock.", front("World Clock")),
           ("What does this page say?", says(r"time|clock|city|date"))),
    *_site("map", "https://www.openstreetmap.org/",
           ("Search for Vereeniging on this map.", inside("OpenStreetMap", "Vereeniging")), ("Zoom in on the map.", says(r"zoom|done|in")),
           ("What is the title of this page?", says(r"openstreetmap|map"))),
]
assert len(UNSEEN) == 30 and len({c.id for c in UNSEEN}) == 30
