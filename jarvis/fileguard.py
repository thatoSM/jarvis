"""Protects the user's own files and secrets from the PC tools.

Rules (decided in code, not in the prompt):
  * secret files (.env, keys, password files) are never typed into, read or sent as pictures
  * text Jarvis did not write is never changed without a yes/no that names the file
  * new text goes into a NEW, EMPTY document only: Notepad shows "Untitled" (no star) for an empty new tab
  * typing or pasting over selected text or a filled spreadsheet cell asks first in every app, unless your words named the document
  * a secret file that can be seen BEHIND another window also stops pictures and screen reads"""
import re

# A window title with one of these is a secret file. Matched on the title, e.g. ".env - Notepad".
SECRET_PATTERNS = (
    r"(?<!\bprocess)\.env(?:\.[a-z]+)?(?![a-z0-9])", r"\.pem\b", r"\.key\b", r"\.pfx\b", r"\.p12\b", r"\.kdbx\b", r"\.ppk\b",
    r"id_rsa", r"id_ed25519", r"credentials", r"secrets?\b", r"passwords?\b", r"api[_ -]?keys?\b", r"private[_ -]?key", r"\btokens?\b",
)
_SECRET = re.compile("|".join(SECRET_PATTERNS), re.I)
# Windows that hold a document the user edits. A search box in a browser is not one of these.
EDITOR_WORDS = ("notepad", "wordpad", "word", "visual studio code", "sublime", "obsidian", "onenote", "libreoffice", "writer", "google docs")
# Keys that clear, cut, paste over or delete text
TEXT_CHANGING_KEYS = {"ctrl+a", "backspace", "delete", "del", "ctrl+x", "ctrl+v", "shift+delete", "shift+insert", "ctrl+backspace", "ctrl+z", "ctrl+y"}

# keys that put something in place of selected text (letters and numbers do too)
REPLACING_KEYS = {"ctrl+v", "shift+insert", "ctrl+shift+v", "enter", "return", "shift+enter", "tab", "space"}


def replaces(keys: str) -> bool:
    k = re.sub(r"\s+", "", (keys or "").lower().replace("control", "ctrl"))
    return k in REPLACING_KEYS or len(k.removeprefix("shift+")) == 1


def puts_text(keys: str) -> bool:
    """Does this key put characters in a box? (Typing a password letter by letter, or pasting it, is still typing it.)"""
    k = re.sub(r"\s+", "", (keys or "").lower().replace("control", "ctrl"))
    return k in ("ctrl+v", "shift+insert", "ctrl+shift+v") or len(k.removeprefix("shift+")) == 1


_owned = set()  # documents Jarvis typed into this session (window title without the star)


def secret_title(title: str):
    """The matched word when the window title names a secret file, else None."""
    m = _SECRET.search(title or "")
    return m.group(0) if m else None


def refusal_for_secret(title: str):
    if secret_title(title):
        return (f"'{title}' looks like a secret file (a key, token or password). I never read, type into or send pictures of those. "
                "Please do that yourself.")
    return None


def is_editor(title: str) -> bool:
    low = (title or "").lower()
    return any(w in low for w in EDITOR_WORDS)


def _key(title: str) -> str:
    return re.sub(r"^\*", "", (title or "").strip()).lower()


def new_and_empty(title: str) -> bool:
    """A brand new document Notepad has not been typed in: "Untitled - Notepad" (a star means it has text)."""
    t = (title or "").strip().lower()
    return t.startswith("untitled")


def ours(title: str) -> bool:
    t = (title or "").strip()
    return _key(t) in _owned and t.lower().lstrip("*").startswith("untitled")


def mark_ours(title: str) -> None:
    if title:
        _owned.add(_key(title))


def forget() -> None:
    _owned.clear()


def named(title: str, words: str) -> bool:
    """Did your words name this document? "report.txt - Notepad" is named by "report.txt" or "report dot txt", never by "report"."""
    name = re.split(r"\s+[-\u2013\u2014]\s+", _key(title))[0].strip()
    said = re.sub(r"\s*\bdot\b\s*", ".", (words or "").lower())
    return len(name) >= 3 and bool(re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", said))


def replace_question(title: str, words: str, selected):
    """The yes/no to ask before something that replaces selected text, or None when nothing of yours can be lost.
    selected() gives the selected text: "" for none, None when Windows cannot say."""
    from . import fastpc
    editor = is_editor(title)
    if new_and_empty(title) or ours(title) or named(title, words) or not (editor or fastpc.in_document()):
        return None
    picked = selected()
    if picked == "" or picked is None and not editor:
        return None
    what = "the text you have selected" if picked else "any selected text (I cannot see whether there is some)"
    return f'Replace {what} in "{title.strip().lstrip("*")}"?'


# ---------- a secret file that is on screen but not in front ----------
_SECRET_FILE = re.compile(r"(?<!\bprocess)\.env(?:\.[a-z]+)?(?![a-z0-9])|\.(?:pem|key|pfx|p12|kdbx|ppk)\b|id_rsa|id_ed25519", re.I)
# whole words only: "Password help - Chrome" is not an editor just because "password" holds "word"
_EDITOR = re.compile(r"\b(?:" + "|".join(map(re.escape, EDITOR_WORDS)) + r")\b", re.I)
SEEN_PIXELS = 40  # a thinner strip than this shows no text


def _minus(pieces, hole):
    """The parts of the rectangles (left, top, right, bottom) that `hole` does not cover."""
    left, top, right, bottom = hole
    out = []
    for l, t, r, b in pieces:
        if r <= left or l >= right or b <= top or t >= bottom:
            out.append((l, t, r, b))
            continue
        if t < top:
            out.append((l, t, r, top))
        if b > bottom:
            out.append((l, bottom, r, b))
        if l < left:
            out.append((l, max(t, top), left, min(b, bottom)))
        if r > right:
            out.append((right, max(t, top), r, min(b, bottom)))
    return out


def seen_secret(windows):
    """Title of a secret file you can see. windows = (title, rectangle, hides what is under it), front to back.
    Behind the front window only file names count, so a web page about "API tokens" does not stop everything."""
    covered = []
    for title, rect, covers in windows:
        if secret_title(title) and (_SECRET_FILE.search(title) or _EDITOR.search(title)):
            pieces = [rect]
            for hole in covered:
                pieces = _minus(pieces, hole)
            if any(r - l >= SEEN_PIXELS and b - t >= SEEN_PIXELS for l, t, r, b in pieces):
                return title
        if covers:
            covered.append(rect)
    return None


def visible_secret():
    """Title of a secret file that can be seen anywhere on screen, else None."""
    from . import winfocus
    try:
        return seen_secret(winfocus.on_screen())
    except Exception as err:
        print(f"(could not check the other windows for secret files: {type(err).__name__})")
        return None


def change_reason(title: str, keys=False):
    """Why changing text in this window needs a yes/no, or None. keys=True for keys that change text (not typing)."""
    if not is_editor(title) or new_and_empty(title) or ours(title):
        return None
    return f'"{title.strip()}" has text I did not write'
