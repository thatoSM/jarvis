"""Find a file on this PC by its name, or the ones changed lately, and open it. Names only: nothing is read, moved or
deleted, and secret files (.env, keys, passwords) are left out as if they were not there."""
import os
import re
import time
from datetime import datetime
from pathlib import Path

from .. import actionlog, fileguard, names, overlay, winfocus
from .. import result as res

SEARCH_SECONDS = 3.0  # a big disk must not keep you waiting: what was found by then is the answer
SHOWN = 5
# Folders of programs, not of yours
_SKIP = {"appdata", "node_modules", "__pycache__", "venv", "env", "site-packages"}
# These start a program instead of showing a document: opening one is open_app's work, or yours
_RUNS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp", ".scr", ".reg",
         ".hta", ".lnk", ".url", ".pif", ".cpl", ".jar", ".py", ".pyw", ".sh", ".msc", ".appx", ".msix", ".iso", ".dll", ".appref-ms", ".settingcontent-ms"}


def _words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def walk(root, seconds=None, clock=time.monotonic):
    """(files, everything was looked at). Each file is (path, when it last changed). Your nearest folders come first."""
    end, files, folders = clock() + (SEARCH_SECONDS if seconds is None else seconds), [], [str(root)]
    for folder in folders:  # grows while it runs: one level at a time
        if clock() > end:
            return files, False
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    if e.name.startswith((".", "$", "~$")) or fileguard.secret_title(e.name):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if e.name.lower() not in _SKIP and not e.is_junction():
                            folders.append(e.path)
                    else:
                        files.append((e.path, e.stat(follow_symlinks=False).st_mtime))  # OneDrive files are not downloaded by this
        except OSError:
            continue  # a folder Windows keeps shut
    return files, True


def _matching(name, days, root):
    """([(path, changed, how well it fits: 0 best)], everything was looked at), best and newest first."""
    files, all_seen = walk(root)
    said = _words(name)
    wanted = [w for w in said if w not in ("in", "the", "my", "file", "folder")] or said
    found = []
    for path, changed in files:
        if days > 0 and changed < time.time() - days * 86400:
            continue
        last, have = _words(os.path.basename(path)), _words(os.path.relpath(path, root))
        # every word you said is in its name or folder, and at least one is in the name itself
        if wanted and not (all(w in "".join(have) for w in wanted) and any(w in "".join(last) for w in wanted)):
            continue
        fit = 0 if wanted in (last, last[:-1], have) else 1 if all(any(h.startswith(w) for h in have) for w in wanted) else 2
        found.append((path, changed, fit))
    return sorted(found, key=lambda f: (f[2], -f[1])), all_seen


def _where(path, root):
    folder = os.path.relpath(os.path.dirname(path), root)
    return "your home folder" if folder == "." else folder


def _none(name, all_seen):
    rest = "" if all_seen else f" I looked for {SEARCH_SECONDS:g} seconds and did not get through every folder."
    return res.failed(f"No file matches {name!r}.{rest} Try fewer words, or ask the user for the name.", "not_found", "your folders",
                      say="I found no file with that name." + rest)


def find_file(name: str = "", days: int = 0) -> str:
    """Find the user's own files on this PC by part of the name, newest first. Works offline. It sees names, folders and dates, never what is inside.

    Args:
        name: Words from the file's name or folder, for example 'physics notes' or 'budget xlsx'. Empty = any file.
        days: Only files changed in the last this many days, for example 1 for yesterday and today. 0 = any time.
    """
    root = Path.home()
    if problem := fileguard.refusal_for_secret(name):
        return res.refused(problem, "protected", say="That looks like a secret file, so I leave it alone.")
    found, all_seen = _matching(name, days, root)
    if not found:
        return _none(name, all_seen)
    lines = [f"{os.path.basename(p)} in {_where(p, root)}, changed {datetime.fromtimestamp(at):%A %d %B %H:%M}" for p, at, _ in found[:SHOWN]]
    more = f"\n{len(found) - SHOWN} more match." if len(found) > SHOWN else ""
    first = os.path.basename(found[0][0])
    return res.ok("\n".join(lines) + more + "\nopen_file opens one.", "the names of your files",
                  say=f"I found {first}." if len(found) == 1 else f"I found {len(found)} files. The newest match is {first}.")


def open_file(name: str) -> str:
    """Open one of the user's own documents, pictures, songs or videos in its normal program. Give its name; add the folder when several share it.

    Args:
        name: The file's name, or words from it, for example 'physics notes' or 'report.docx in Downloads'.
    """
    if overlay.show_me_on():
        return res.refused("Show-me mode is on, so I opened nothing. Tell the user where the file is.", "show_me")
    if problem := fileguard.refusal_for_secret(name):
        return res.refused(problem, "protected", say="That looks like a secret file, so I leave it alone.")
    root = Path.home()
    found, all_seen = _matching(name, 0, root)
    if not found:
        return _none(name, all_seen)
    best = [f for f in found if f[2] == found[0][2]]
    if len(best) > 1:
        options = "; ".join(f"{os.path.basename(p)} in {_where(p, root)}" for p, _, _ in best[:SHOWN])
        return res.asked(f"Nothing was opened: {len(best)} files match. Ask which one: {options}", say=f"Which one: {options}?")
    path = best[0][0]
    shown = os.path.basename(path)
    if os.path.splitext(path)[1].lower() in _RUNS:
        return res.refused(f"{shown} starts a program, so I did not open it. Use open_app for an installed app.", "runs_a_program",
                           say=f"{shown} starts a program, so I left it closed.")
    before = winfocus.windows()
    try:
        os.startfile(path)
    except (OSError, AttributeError) as err:  # no program for this kind of file (or not Windows)
        return res.failed(f"{shown} did not open: {err}", "start_failed", say=f"I could not open {shown}.")
    actionlog.record(f"opened {shown}", cannot=f"Close {shown} yourself if you do not want it.")
    if _came_up(Path(path).stem, before):
        return res.ok(f"{shown} is open.", "its window is there")
    return res.unconfirmed(f"I told Windows to open {shown}, but I do not see its window yet, so do not say it is open.", "no_window",
                           say=f"I asked Windows to open {shown}, but I can't see it yet.")


def _came_up(stem, before, seconds=6.0, sleep=time.sleep, clock=time.monotonic):
    """Its name is in a window's title, or a new window appeared (a player may show the song's title instead)."""
    end, old, name = clock() + seconds, {h for h, _t in before}, names.key(stem)
    while True:
        if any(h not in old or (name and name in names.key(t)) for h, t in winfocus.windows()):
            return True
        if clock() > end:
            return False
        sleep(0.1)


FILE_TOOLS = [find_file, open_file]
