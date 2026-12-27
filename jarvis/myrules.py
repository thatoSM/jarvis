"""The only two lists that limit Jarvis. Everything that is on neither of them, he just does.

  ASK FIRST  he asks yes or no before it. Your copy is data\\my-rules.txt: edit it as you like.
  NEVER      he refuses, even if you say yes. These four are fixed HERE, in code, so a mishearing or a bad edit cannot
             remove them. In the file you can only ADD to them."""
import re

from . import chesspage, config, gpumanager, uia

ASK_DEFAULTS = {
    "delete": "delete, remove, erase, discard, uninstall, empty recycle bin, empty bin, move to trash, format, factory reset",
    "send": "send, reply, reply all, forward, submit, share",
    "post": "post, publish, tweet, upload",
    "buy": "buy, purchase, order, place order, checkout, check out, subscribe",
    "install": "install",
    "run a command": "command prompt, powershell, terminal, registry editor, windows security, cmd.exe, run",
    "close unsaved work": "don't save, dont save, do not save",
}
NEVER_LOCKED = ("typing passwords", "payments", "any input in online games", "any input in chess against people")

_PAY_BUTTONS = ("pay", "pay now", "make payment", "confirm payment", "complete payment", "complete purchase", "send money", "transfer")
_BANK_BUTTONS = ("confirm", "approve", "authorise", "authorize")  # on a bank or payment page these move the money
_BANK_PAGE = ("bank", "banking", "fnb", "absa", "nedbank", "capitec", "standard bank", "investec", "tymebank", "discovery bank",
              "paypal", "payfast", "paystack", "payment", "checkout", "efiling")
# the window a match is being played in (not the launcher), and browser games
_ONLINE_GAMES = re.compile(r"league of legends \(tm\) client|^valorant\b|^fortnite\b|^counter-strike|^dota 2$|^apex legends|^roblox$|"
                           r"^call of duty|\btorn\b.*(?:torn\.com|google chrome|edge|brave)|torn\.com", re.I)
# places where Enter sends something to other people
_TALKS = re.compile(r"whatsapp|gmail|outlook|\bmail\b|messenger|discord|slack|\bteams\b|telegram|\bsignal\b|compose|new message|"
                    r"\bchat\b|instagram|facebook|linkedin|reddit|phone link|\bx\.com\b|/ x\b", re.I)
_TALK_BOX = re.compile(r"\bmessage\b|\bcomment\b|\breply\b|what'?s happening|write a post|compose", re.I)
_UNSAVED = re.compile(r"^\s*[*●•]|^\s*(?:untitled|document\d+|book\d+|presentation\d+)\b|\bunsaved\b|\bcompose\b|\bnew message\b|\bdraft\b", re.I)

HEADER = """# Jarvis: my rules. Everything that is NOT in these two lists, he just does.
# ASK FIRST: he asks yes or no before a button or action with one of these words. Edit as you like.
# NEVER: he refuses. The four lines below are also locked in the code, so deleting them here changes nothing.
#        To add your own, write:  window: <words in a window's title>
"""


def path():
    return config.DATA_DIR / "my-rules.txt"


def default_text() -> str:
    return HEADER + "\n[ask first]\n" + "".join(f"{k}: {v}\n" for k, v in ASK_DEFAULTS.items()) + "\n[never]\n" + "".join(f"{n}\n" for n in NEVER_LOCKED)


def ensure() -> None:
    """Write the file the first time, so there is something to edit."""
    try:
        if not path().exists():
            path().parent.mkdir(parents=True, exist_ok=True)
            path().write_text(default_text(), encoding="utf-8")
    except OSError:
        pass  # without the file the defaults apply


def load():
    """({ask category: (words)}, [extra never words in a window title]). Read every time, so an edit works at once."""
    try:
        text = path().read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = default_text()
    ask, never, section = {}, [], ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line.strip("[] ").lower()
            continue
        key, colon, value = line.partition(":")
        if section == "ask first" and colon:
            ask[key.strip().lower()] = tuple(w.strip().lower() for w in value.split(",") if w.strip())
        elif section == "never" and colon and key.strip().lower() == "window" and value.strip():
            never.append(value.strip().lower())
    if "[ask first]" not in text.lower():  # a broken file must not mean "never ask"
        ask = {k: tuple(w.strip() for w in v.split(",")) for k, v in ASK_DEFAULTS.items()}
    return ask, never


def _has(text: str, words) -> bool:
    low = (text or "").lower().replace("’", "'")
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) for w in words)


LONG_LABEL = 80  # longer than any button or menu item's name


def asks_for(label: str):
    """The ASK FIRST category a button or menu item falls under, else None."""
    if len(label or "") > LONG_LABEL:
        label = label[:40]  # a link's whole description is not a button name ("we post new videos" does not post anything)
    for category, words in load()[0].items():
        if category != "run a command" and _has(label, words):
            return category
    return None


def command_window(title: str) -> bool:
    """Typing here would be running a command."""
    words = load()[0].get("run a command", ())
    low = (title or "").strip().lower()
    return ("run" in words and low == "run") or _has(low, [w for w in words if w != "run"])


def enter_category(title: str, field: str = ""):
    """What pressing Enter would do here, if it is on the ASK FIRST list, else None."""
    ask = load()[0]
    if command_window(title):
        return "run a command"
    if "send" in ask and (_TALKS.search(title or "") or _TALK_BOX.search(field or "")):
        return "send"
    return None


def talk_window(title: str) -> bool:
    return bool(_TALKS.search(title or ""))


def marked_unsaved(title: str) -> bool:
    """The app itself marks this title as not saved yet (* or a dot in front)."""
    return bool(re.match(r"\s*[*●•]", title or ""))


def unsaved(title: str) -> bool:
    """Closing this would truly lose work."""
    # WHY not "Untitled - Notepad" or Paint: Notepad marks unsaved text with *, and Paint asks "save?" itself if you drew anything
    if re.fullmatch(r"untitled\s*[-–]\s*(?:notepad|paint)", (title or "").strip(), re.I):
        return False
    return "close unsaved work" in load()[0] and bool(_UNSAVED.search(title or ""))


# programs that keep work in tabs: when Windows cannot list their tabs, closing them is asked about
_TABBED = re.compile(r"notepad|visual studio code|sublime|\bword\b|\bexcel\b|powerpoint|chrome|\bedge\b|firefox|brave", re.I)


# programs that hold documents: only their windows are ever asked about. A calculator or a player closes at once.
_DOCUMENTS = re.compile(_TABBED.pattern.split("|chrome")[0] + r"|wordpad|paint\b|onenote|libreoffice|writer|impress|photoshop|gimp|blender|"
                        r"audacity|outlook|studio", re.I)


def _tab_saved(name: str):
    """True or False when the tab's own name says whether it is saved, None when it does not."""
    low = (name or "").strip().lower()
    if marked_unsaved(low) or re.search(r"(?<!un)modified\.?$|\bunsaved\b", low):
        return False
    return True if re.search(r"\bunmodified\.?$", low) else None


def unsaved_window(handle, title: str) -> str:
    """Why closing this whole window could lose work: "" when it cannot. Every tab counts, not only the one in front."""
    if unsaved(title):
        return "It has work you have not saved."
    if "close unsaved work" not in load()[0] or not _DOCUMENTS.search(title or ""):
        return ""
    from . import savecheck
    if why := savecheck.doubt(handle, title):
        return why
    if not _TABBED.search(title or ""):
        return ""  # no document tabs (Paint's "Home" and "View" are not documents); its own "save?" box still guards the work
    names = uia.tabs(handle) if handle else None
    if names is None:
        return "I cannot see its tabs, so it may have work you have not saved." if _TABBED.search(title or "") else ""
    states = [_tab_saved(n) for n in names]
    if False in states:
        return "A tab in it has work you have not saved."
    if len(names) > 1 and None in states:
        return f"It has {len(names)} tabs and I cannot tell whether they are all saved."
    return ""


def bank_page(title: str) -> bool:
    return _has(title, _BANK_PAGE)


def payment(label: str, title: str = "") -> bool:
    return _has(label, _PAY_BUTTONS) or (bank_page(title) and _has(label, _BANK_BUTTONS))


def never_input(*titles) -> str:
    """Why no click, key or typing may go to these windows: "" when it may. Checked right before every input."""
    if words := chesspage.input_refusal(*titles):
        return words
    if gpumanager.game_running() or any(_ONLINE_GAMES.search(t.strip()) for t in titles if t):
        return "A game is running, and I never send input to online games."
    extra = load()[1]
    if any(_has(t, extra) for t in titles if t):
        return "That window is on your never list, so I send nothing to it."
    return ""
