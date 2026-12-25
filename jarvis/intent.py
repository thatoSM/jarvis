"""Did the user ask about the computer? Only for the small model on this PC: its report tools (system_check, system_details)
answer only when your words are about the computer, because it sometimes calls them by itself and reads out disk news nobody
asked for. Google's models are never refused by a word list ("close the red client" needs the list of programs): when the words
do not sound like the computer, the report only carries a note to use it for the job and not to read out PC news."""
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


def set_local(on):
    """True while the model on this PC is running a tool."""
    _state.local = on


def heard():
    """What the user said (thread-local, set by the Live tool runner and the text path), or ''."""
    return getattr(_state, "text", None) or ""


def about_pc() -> bool:
    """Do your words sound like a question about the computer? With none on record they are taken to."""
    text = getattr(_state, "text", None)
    return True if text is None else bool(_PC_WORDS.search(text))


def asked_about_pc() -> bool:
    """May a report tool run? Always, except for the small model on this PC when the words are about something else."""
    return not getattr(_state, "local", False) or about_pc()


def tab_only() -> bool:
    """Asked to close or switch a tab, and not to open anything: then nothing new is ever opened."""
    said = heard().lower()
    return bool(re.search(r"\b(close|switch|go back)\b[^.?!]*\btabs?\b", said)) and not re.search(r"\b(open|reopen|new|launch|start)\b", said)


def search_type_only() -> bool:
    """"Type X in the search bar" (Windows search, not a web page): type it and stop."""
    said = heard().lower()
    return (bool(re.search(r"\b(type|write|put)\b[^.?!]*\b(search (bar|box|field)|windows search|taskbar search)\b", said))
            and not re.search(r"\b(page|website|site|browser|tab|enter|open|launch|start|run)\b", said))


QUIET_NOTE = ("(Use this only for what the user asked. Do not mention disks, temperatures or system health unless that "
              "answers them.)\n")
NOT_ASKED = ("The user did not ask about the computer, so do not report on it. "
             "Answer what they actually asked and do not mention disks, temperatures or system health.")
