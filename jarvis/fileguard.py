"""Protects the user's own files and secrets from the PC tools.

Rules (decided in code, not in the prompt):
  * secret files (.env, keys, password files) are never typed into, read or sent as pictures
  * text Jarvis did not write is never changed without a yes/no that names the file
  * new text goes into a NEW, EMPTY document only: Notepad shows "Untitled" (no star) for an empty new tab"""
import re

# A window title with one of these is a secret file. Matched on the title, e.g. ".env - Notepad".
SECRET_PATTERNS = (
    r"(?<![a-z0-9])\.env(?:\.[a-z]+)?(?![a-z0-9])", r"\.pem\b", r"\.key\b", r"\.pfx\b", r"\.p12\b", r"\.kdbx\b", r"\.ppk\b",
    r"id_rsa", r"id_ed25519", r"credentials", r"secrets?\b", r"passwords?\b", r"api[_ -]?keys?\b", r"private[_ -]?key", r"\btokens?\b",
)
_SECRET = re.compile("|".join(SECRET_PATTERNS), re.I)
# Windows that hold a document the user edits. A search box in a browser is not one of these.
EDITOR_WORDS = ("notepad", "wordpad", "word", "visual studio code", "sublime", "obsidian", "onenote", "libreoffice", "writer")
# Keys that clear, cut, paste over or delete text
TEXT_CHANGING_KEYS = {"ctrl+a", "backspace", "delete", "del", "ctrl+x", "ctrl+v", "shift+delete", "shift+insert", "ctrl+backspace", "ctrl+z", "ctrl+y"}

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


def change_reason(title: str, keys=False):
    """Why changing text in this window needs a yes/no, or None. keys=True for keys that change text (not typing)."""
    if not is_editor(title) or new_and_empty(title) or ours(title):
        return None
    return f'"{title.strip()}" has text I did not write'
