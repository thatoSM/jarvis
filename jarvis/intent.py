"""Did the user ask about the computer? Tools that report on the PC (system_check, system_details) only answer when the
user's own words are about it. WHY in code and not only in the prompt: a small local model sometimes calls system_check
by itself and then reads out disk or temperature news nobody asked for."""
import re
import threading

_PC_WORDS = re.compile(
    r"\b(system|status|computer|pc|laptop|machine|disks?|drives?|storage|space|memory|ram|gpu|graphics|video card|"
    r"temperatures?|hot|heat|overheat\w*|cpu|processor|startup|start ?up|boot|programs?|apps?|installed|services?|"
    r"network|wi-?fi|internet|connection|online|offline|ollama|python|git|projects?|repos?|repositor\w+|commits?|"
    r"health|healthy|running|slow|fan|how are you doing)\b", re.IGNORECASE)

_PC_TASK = re.compile(r"\b(screen|click|type|write|window|tab|open|close|switch|scroll|press|website|page|browser|notepad|chrome|edge|"
                      r"calculator|search|go to|look at|minimi[sz]e|maximi[sz]e|download|fill)\b", re.IGNORECASE)
_HARMLESS = re.compile(r"^\W*(?:(?:ok|okay|hey|jarvis|please|can you|could you)\W+)*(open|show|go to|switch to|set a timer|start a timer|"
                       r"what(?:'?s| is) the (?:time|date))\b", re.IGNORECASE)
_RISKY = re.compile(r"\b(delete|remove|send|buy|pay|close|install|uninstall|format|shut ?down|restart)\b", re.IGNORECASE)


def looks_pc_task(text: str) -> bool:
    """These words may need the screen: worth reading the front window before the model asks for it."""
    return bool(_PC_TASK.search(text or ""))


def harmless(text: str) -> bool:
    """A command that only opens or shows something: if it went wrong, nothing is lost."""
    return bool(_HARMLESS.search(text or "")) and not _RISKY.search(text or "")


_state = threading.local()


def set_user_text(text):
    _state.text = text


def heard():
    """What the user said (thread-local, set by the Live tool runner and the text path), or ''."""
    return getattr(_state, "text", None) or ""


def asked_about_pc() -> bool:
    """True when the current question is about the PC. With no question on record (direct calls, tests) it is allowed."""
    text = getattr(_state, "text", None)
    return True if text is None else bool(_PC_WORDS.search(text))


def tab_only() -> bool:
    """Asked to close or switch a tab, and not to open anything: then nothing new is ever opened."""
    said = heard().lower()
    return bool(re.search(r"\b(close|switch|go back)\b[^.?!]*\btabs?\b", said)) and not re.search(r"\b(open|reopen|new|launch|start)\b", said)


def search_type_only() -> bool:
    """"Type X in the search bar" (Windows search, not a web page): type it and stop."""
    said = heard().lower()
    return (bool(re.search(r"\b(type|write|put)\b[^.?!]*\b(search (bar|box|field)|windows search|taskbar search)\b", said))
            and not re.search(r"\b(page|website|site|browser|tab|enter|open|launch|start|run)\b", said))


NOT_ASKED = ("The user did not ask about the computer, so do not report on it. "
             "Answer what they actually asked and do not mention disks, temperatures or system health.")
