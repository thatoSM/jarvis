"""Closing Notepad with unsaved text: save a copy first, prove it is on disk, and close without asking.

WHY (Thato, 28 December): fewer questions. Nothing can be lost by closing once the file holds the words, so the only things
left to ask about are a secret file and "close without saving". A document that has a file of its own is not touched: the
new words go into a copy."""
import re
from datetime import datetime
from pathlib import Path

from . import confirm, fileguard, savecheck, uia

FOLDER = "Jarvis saved"
_WITHOUT = re.compile(r"\bwithout sav\w*|\b(?:don't|dont|do not) save\b|\bdiscard\b|\bthrow (?:it|that) away\b", re.I)
_STATE = re.compile(r"\.?\s*\b(?:un)?modified\.?$|^\W*[*\u25cf\u2022]\s*", re.I)  # "notes.txt. Modified." on the tab, "*" in the title


def _name(tab: str, text: str) -> str:
    """A clear file name: the document's own name, else its first words and the time."""
    own = _STATE.sub("", savecheck._NOTEPAD.sub("", tab or "")).strip(" .*")
    if Path(own).suffix and len(own) < 80:
        return f"{Path(own).stem} (copy){Path(own).suffix}"
    words = " ".join(re.sub(r"[^\w' -]+", " ", text.strip().split("\n")[0]).split()[:6])[:40].strip()
    return f"{words or 'note'} {datetime.now():%Y-%m-%d %H%M}.txt"


def _write(text: str, name: str) -> Path:
    """Write it under `name` in Documents\\Jarvis saved, never over a file. The path, only when the disk holds the text."""
    folder = savecheck.folder("documents") / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    wanted = Path(re.sub(r'[<>:"/\\|?*]', " ", name))
    path, n = folder / wanted, 1
    while True:
        try:
            with open(path, "x", encoding="utf-8", newline="") as out:  # "x": fails on a file that is there
                out.write(text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n"))
            break
        except FileExistsError:
            n += 1
            path = folder / f"{wanted.stem} {n}{wanted.suffix}"
    if not savecheck.holds(path, text):
        raise OSError(f"{path} does not hold the text")
    return path


def before_close(handle, title: str, why: str, one_tab: bool = False):
    """`why` = why closing could lose work (myrules.unsaved_window). Returns what to do:
    ("saved", line) it is safe to close now; ("ask", why) you must say yes; ("stop", line) do not close, and say so."""
    words = confirm.current().words or ""
    if _WITHOUT.search(words):
        return "ask", why
    if fileguard.secret_title(title):
        return "ask", why
    name = savecheck._NOTEPAD.sub("", title).strip(" *\u25cf\u2022")
    stop = lambda reason: ("stop", f"I did not close {name or 'it'}: {reason} Say \"close without saving\" if you want that.")
    if not savecheck._NOTEPAD.search(title or ""):
        return stop("it has work you have not saved, and I cannot save it and prove it myself.")
    tabs = uia.tabs(handle) if handle else None
    if tabs is None:
        return stop("I could not read its tabs, so I cannot save it first.")
    front = next((i for i, tab in enumerate(tabs) if _STATE.sub("", tab).strip() == _STATE.sub("", name).strip()), None)
    wanted = [front] if one_tab else list(range(len(tabs))) or [None]  # no tabs: the old Notepad, one document
    if one_tab and len(tabs) > 1 and front is None:
        return stop("I could not tell which tab is in front.")
    saved = []
    try:
        for index in wanted:
            tab = tabs[index] if index is not None and index < len(tabs) else title
            if len(tabs) > 1 and not (index == front and one_tab) and not uia.select_tab(handle, index):
                return stop("I could not look at one of its tabs.")
            if fileguard.secret_title(tab):
                return "ask", why
            box = uia.read_text(handle)
            if box is None:
                return stop("I could not read its text, so I cannot save it first.")
            text = box.get("text", "")
            if not text.strip() or savecheck.on_disk(_STATE.sub("", savecheck._NOTEPAD.sub("", tab)).strip(), text):
                savecheck.keep_note(text)
                continue
            if len(text) >= savecheck._READ_LIMIT:
                return stop("its text is too long for me to read back whole.")
            saved.append(_write(text, _name(tab, text)))
            savecheck.keep_note(text, saved[-1])
    except OSError as err:
        return stop(f"I could not prove the copy was saved ({str(err)[:60]}).")
    if not saved:
        return "saved", ""
    where = ", ".join(p.name for p in saved)
    return "saved", f"I saved {'copies' if len(saved) > 1 else 'a copy'} in Documents, {FOLDER}: {where}."
