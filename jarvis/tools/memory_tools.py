"""Tools for long-term facts. They only touch the SQLite database, never the system."""
from .. import memory


def remember_fact(key: str, value: str) -> str:
    """Save a fact about the user for later, e.g. key='favourite colour', value='blue'.
    Saving the same key again replaces the old value."""
    key = key.strip().lower()
    with memory.db():
        memory.db().execute(
            "INSERT INTO facts (key, value, updated) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated = excluded.updated",
            (key, value.strip(), memory._now()),
        )
    return f"Saved: {key} = {value}"


def recall_facts(query: str = "") -> str:
    """Look up saved facts about the user. Give a word to filter by, or leave empty to list all."""
    rows = memory.db().execute(
        "SELECT key, value FROM facts WHERE key LIKE ? ESCAPE '\\' OR value LIKE ? ESCAPE '\\' ORDER BY key",
        (memory.like(query), memory.like(query)),
    ).fetchall()
    if not rows:
        return "No matching facts saved."
    return "\n".join(f"{k}: {v}" for k, v in rows)
