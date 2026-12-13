"""SQLite storage: chat history, remembered facts, and StudyStash notes.
Uses only Python's built-in sqlite3, so there is nothing extra to install."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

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
        _db = sqlite3.connect(DB_PATH, check_same_thread=False)
        _db.executescript(_SCHEMA)
    return _db


def like(text: str) -> str:
    # Escape % and _ so a search for "100%" is matched literally
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---- chat history ----
def save_message(role: str, text: str) -> None:
    with db():  # "with" commits the change
        db().execute("INSERT INTO messages (role, text, created) VALUES (?, ?, ?)", (role, text, _now()))


def recent_messages(limit: int = 20) -> list[tuple[str, str]]:
    rows = db().execute("SELECT role, text FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    rows.reverse()
    while rows and rows[0][0] != "user":  # Gemini history must start with a user turn
        rows.pop(0)
    return rows


def replace_last_message(text: str) -> None:
    """Used when you interrupt Jarvis: the saved reply becomes only what you actually heard."""
    with db():
        db().execute("UPDATE messages SET text = ? WHERE id = (SELECT MAX(id) FROM messages)", (text,))


def clear_messages() -> None:
    with db():
        db().execute("DELETE FROM messages")


# ---- facts ----
def all_facts() -> list[tuple[str, str]]:
    return db().execute("SELECT key, value FROM facts ORDER BY key").fetchall()
