""""Close everything except ...": code makes the list from the open windows, never the model.

His words there name what to KEEP, so the usual rule (only a window his words name may be touched) is turned round here."""
import re
import sys

from . import myrules, savecheck, winfocus

_ASKS = re.compile(r"\b(?:everything|all(?:\s+\w+){0,2}\s+(?:windows|apps|programs))\b.*?\b(?:except(?:\s+for)?|but|apart from|other than|besides)\b(.*)",
                   re.I | re.S)
_NEXT_JOB = re.compile(r"\bthen\b|[.;?!]|\band\s+(?=(?:open|close|type|tell|put|go|search|play|make)\b)", re.I)
_FILLER = re.compile(r"\b(?:the|my|your|our|app|apps|application|window|windows|program|programs|one|ones|tab|please|also)\b", re.I)
_SYSTEM = {"", "program manager", "windows input experience", "taskbar", "desktop", "search", "start", "jarvis",
           "nvidia geforce overlay"}
_TERMINAL = re.compile(r"powershell|command prompt|terminal|cmd\.exe", re.I)


def kept_names(words: str) -> list:
    """What he said to keep, or [] when this is not a "close everything except" request."""
    said = _ASKS.search(words or "")
    if not said or not re.search(r"\b(close|shut|quit|exit)\b", words, re.I):
        return []
    tail = _NEXT_JOB.split(said[1])[0]
    names = [" ".join(_FILLER.sub(" ", part).split()).strip(" -'\"") for part in re.split(r",|\band\b|\bor\b|&", tail)]
    return [n.lower() for n in names if n]


def is_kept(name: str, title: str) -> bool:
    if name.rstrip("s") == "browser":
        return winfocus.is_browser(title)
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", title.lower()))


def protected(title: str, handle) -> bool:
    """Windows itself, and Jarvis: closing its console would end Jarvis."""
    if title.replace("\u200b", "").strip().lower() in _SYSTEM:
        return True
    if sys.platform != "win32" or handle is None:
        return False
    if winfocus.cloaked(handle):
        return True
    import ctypes
    return handle == ctypes.windll.kernel32.GetConsoleWindow()


def must_ask(title: str, handle) -> str:
    """The question for a window that is not closed without a yes, else "". (A browser is asked about by the gate.)"""
    if _TERMINAL.search(title):
        return f"Close {title}? Something may be running in it."
    # WHY asked here: the closing key alone would keep a copy of Notepad's words and close it without a word
    if "notepad" in title.lower() and (myrules.unsaved(title) or myrules.unsaved_window(handle or 0, title)
                                       or savecheck.doubt(handle or 0, title)):
        return f"{title} has work that is not saved. Close it too?"
    return ""


def short(titles) -> str:
    names = list(dict.fromkeys(t.rsplit(" - ", 1)[-1].replace("\u200b", "").strip() for t in titles))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
