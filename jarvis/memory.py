"""SQLite storage: chat history, remembered facts, and StudyStash notes.
Uses only Python's built-in sqlite3, so there is nothing extra to install."""
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from . import health, identity

DB_PATH = Path(os.getenv("JARVIS_DB") or Path(__file__).resolve().parent.parent / "data" / "jarvis.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, role TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS facts (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY, subject TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL);
"""

_db = None


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def db() -> sqlite3.Connection:
    """Open the database on first use (creates the data/ folder and tables)."""
    global _db
    if _db is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: the voice loops may call tools from another thread
        _db = _open_or_repair()
        # Older databases have no "action" column: add it (rows keep working, no deletion needed)
        if "action" not in [row[1] for row in _db.execute("PRAGMA table_info(messages)")]:
            with _db:
                _db.execute("ALTER TABLE messages ADD COLUMN action INTEGER")
    return _db


def _connect():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        con.executescript(_SCHEMA)
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("quick_check failed")
    except sqlite3.DatabaseError:
        con.close()  # Windows cannot rename an open file
        raise
    return con


def _open_or_repair():
    """A damaged database (power cut, bad disk) must not stop Jarvis for good: keep the file aside and start a new one."""
    try:
        return _connect()
    except sqlite3.OperationalError:
        raise  # locked or disk full: the file itself is fine, never move it
    except sqlite3.DatabaseError:
        from . import backup  # late: backup imports this module
        if backup.restore(DB_PATH):
            return _connect()
        kept = health.set_aside(DB_PATH)
        print(f"(My memory file was damaged, so I started a new one; the old one is kept as {kept.name}.)")
        return _connect()


def like(text: str) -> str:
    # Escape % and _ so a search for "100%" is matched literally
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---- chat history ----
def save_message(role: str, text: str, action: bool = False) -> None:
    """action=True marks a turn where Jarvis asked yes/no before doing something (open, delete...)."""
    with db():  # "with" commits the change
        db().execute("INSERT INTO messages (role, text, created, action) VALUES (?, ?, ?, ?)",
                     (role, text, _now(), int(action)))


# Old rows (action IS NULL) were saved before we tracked this, so guess from the wording
_LEGACY_ACTION = re.compile(r"\b(open|launch|start|run|delete|remove|forget|clear|erase)\b", re.I)


_floor_id = 0  # messages with an id up to this are "old topics": not replayed into a chat context
_floor_created = None  # same idea by clock (minute resolution): set at start so a restart after a long break begins fresh


def start_context(idle_seconds: float) -> None:
    """New session: only messages from the last `idle_seconds` count as context (a restart within 2 minutes keeps it)."""
    global _floor_created, _floor_id
    _floor_id = 0
    from datetime import timedelta
    _floor_created = (datetime.now() - timedelta(seconds=idle_seconds)).strftime("%Y-%m-%d %H:%M")


def reset_context() -> None:
    """Forget the chat context from here on. Nothing is deleted: facts, notes and the saved history stay."""
    global _floor_id
    _floor_id = db().execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]


def recent_messages(limit: int = 20) -> list[tuple[str, str]]:
    """Plain text of past chats for a new session. Turns that triggered an action are left out:
    replaying "open notepad" made the model do it again on an unrelated question."""
    rows = db().execute("SELECT role, text, action FROM messages WHERE id > ? AND created >= ? ORDER BY id DESC LIMIT ?",
                        (_floor_id, _floor_created or "", limit)).fetchall()
    rows.reverse()
    rows = [(role, identity.show(text), action) for role, text, action in rows]
    kept, skip_reply = [], False
    for role, text, action in rows:
        if role == "user":
            skip_reply = bool(action) or (action is None and bool(_LEGACY_ACTION.search(text)))
            if not skip_reply:
                kept.append((role, text))
        elif not skip_reply and not action:  # a model reply stays only if its user turn stayed
            kept.append((role, text))
    while kept and kept[0][0] != "user":  # Gemini history must start with a user turn
        kept.pop(0)
    return kept


def replace_last_message(text: str) -> None:
    """Used when you interrupt Jarvis: the saved reply becomes only what you actually heard."""
    with db():
        db().execute("UPDATE messages SET text = ? WHERE id = (SELECT MAX(id) FROM messages)", (text,))


def clear_messages() -> None:
    global _floor_id
    _floor_id = 0
    with db():
        db().execute("DELETE FROM messages")


# ---- facts ----
def all_facts() -> list[tuple[str, str]]:
    return db().execute("SELECT key, value FROM facts ORDER BY key").fetchall()
