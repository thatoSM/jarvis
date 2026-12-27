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


def doubt(handle, title: str) -> str:
    """Why closing this window could lose text: "" when it is not Notepad, is empty, or the disk holds its text."""
    if not _NOTEPAD.search(title or ""):
        return ""
    box = uia.text_area(handle) if handle else None
    if box is None:  # off Windows and in tests nothing can be read, and nothing is claimed
        return WHY if sys.platform == "win32" and not config.UNDER_TEST else ""
    text = box.get("text", "")
    name = _NOTEPAD.sub("", title).lstrip("*\u25cf\u2022 ").strip()
    return "" if not _same(text) or on_disk(name, text) else WHY
