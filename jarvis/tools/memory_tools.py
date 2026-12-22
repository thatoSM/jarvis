"""Tools for long-term facts. They only touch the SQLite database, never the system."""
from .. import config, memory
from ..confirm import destructive


def remember_fact(key: str, value: str) -> str:
    """Save a fact about the user for later, e.g. key='favourite colour', value='blue'.
    Saving the same key again replaces the old value."""
    key = key.strip().lower()
    if config.is_name_key(key):  # names heard by the microphone are unreliable ("Travis")
        if config.USER_NAME:
            return f"Not saved: the user's name is always {config.USER_NAME}, whatever the transcript says."
        return "Not saved: speech can mishear names. Put JARVIS_USER_NAME=yourname in the .env file."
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


def _fact_value(key: str):
    row = memory.db().execute("SELECT value FROM facts WHERE key = ?", (key.strip().lower(),)).fetchone()
    return row[0] if row else None


def _forget_precheck(key: str):
    if _fact_value(key) is None:
        return f"No saved fact called '{key}'."


@destructive(lambda key: f"Forget that {key.strip().lower()} is {_fact_value(key)}?", precheck=_forget_precheck)
def forget_fact(key: str) -> str:
    """Delete one saved fact about the user, by its exact key (use recall_facts to find it)."""
    with memory.db():
        memory.db().execute("DELETE FROM facts WHERE key = ?", (key.strip().lower(),))
    return f"Forgot {key.strip().lower()}."


@destructive("Erase the whole saved chat history? Your facts and notes stay.")
def clear_chat_history() -> str:
    """Erase the saved conversation history. Facts and notes are not touched."""
    memory.clear_messages()
    return "Chat history erased (the current conversation ends when Jarvis restarts)."
