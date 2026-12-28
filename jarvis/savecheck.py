"""Is the text in a Notepad window really in a file? Asked before closing it.

WHY: on 27 December a Save window was filled in and Notepad closed, "saved and closed", with nothing having looked at the disk.
A title without * is not proof. Closing is only silent when a file holds exactly what the window holds; else he asks first."""
import os
import re
import sys
from pathlib import Path

from . import config, uia

WHY = "I cannot confirm that its text is saved in a file."
_NOTEPAD = re.compile(r"\s[-\u2013\u2014]\s*notepad\s*$", re.I)
_READ_LIMIT = 20000  # uia.text_area reads this much


def folders():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    roots = [home, *(Path(os.environ[n]) for n in ("OneDrive", "OneDriveConsumer") if os.environ.get(n))]
    return [root / sub for root in roots for sub in ("Documents", "Desktop", "Downloads", "Pictures", "")]


# what Windows calls each folder in the registry
_SHELL = {"documents": "Personal", "desktop": "Desktop", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "My Pictures"}


def folder(name: str):
    """Where "Documents", "Desktop", "Downloads" or "Pictures" really is on this PC (OneDrive can move them). None for another name."""
    key = (name or "documents").strip().lower().removeprefix("my ").removesuffix(" folder")
    if key not in _SHELL:
        return None
    if sys.platform == "win32" and not config.UNDER_TEST:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as shell:
                return Path(os.path.expandvars(winreg.QueryValueEx(shell, _SHELL[key])[0]))
        except OSError:
            pass
    return Path(os.environ.get("USERPROFILE") or Path.home()) / key.capitalize()


def holds(path: Path, text) -> bool:
    """That file exists and holds this text (None = the window could not be read: being there is all that can be checked)."""
    try:
        if not path.is_file():
            return False
        if text is None:
            return True
        held, want = _same(_read(path)), _same(text)
        return held == want or (len(text) >= _READ_LIMIT and held.startswith(want))
    except OSError:
        return False


def _same(text: str) -> str:
    return "".join(text.replace("\ufeff", "").split())


def _read(path: Path) -> str:
    data = path.read_bytes()[:200_000]
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "ignore")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "ignore")


def on_disk(name: str, text: str) -> bool:
    """A file called `name` (with or without its ending) in the usual folders holds exactly this text."""
    want = _same(text)
    for folder in folders():
        for path in (folder / name, folder / f"{name}.txt"):
            try:
                if path.is_file():
                    held = _same(_read(path))
                    if held == want or (len(text) >= _READ_LIMIT and held.startswith(want)):
                        return True
            except OSError:
                pass
    return False


_kept = {}  # text already proven to be on disk -> the file (None: it needed none)


def keep_note(text: str, path=None) -> None:
    _kept[_same(text)] = path


def _is_kept(text: str) -> bool:
    path = _kept.get(_same(text))
    return path is not None and holds(path, text)


def doubt(handle, title: str) -> str:
    """Why closing this window could lose text: "" when it is not Notepad, is empty, or the disk holds its text."""
    if not _NOTEPAD.search(title or ""):
        return ""
    box = uia.read_text(handle, quick=title) if handle else None
    if box is None:  # off Windows and in tests nothing can be read, and nothing is claimed
        return WHY if sys.platform == "win32" and not config.UNDER_TEST else ""
    text = box.get("text", "")
    name = _NOTEPAD.sub("", title).lstrip("*\u25cf\u2022 ").strip()
    return "" if not _same(text) or _is_kept(text) or on_disk(name, text) else WHY
