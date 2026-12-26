"""Tools for long-term facts. They only touch the SQLite database, never the system."""
from .. import config, confirm, memory, mistakes, pagetext, request
from .. import result as res
from ..confirm import destructive


def remember_fact(key: str, value: str) -> str:
    """Save a fact about the user for later, e.g. key='favourite colour', value='blue'.
    Saving the same key again replaces the old value."""
    key = key.strip().lower()
    if config.is_name_key(key):  # names heard by the microphone are unreliable ("Travis")
        if config.USER_NAME:
            return res.refused(f"Not saved: the user's name is always {config.USER_NAME}, whatever the transcript says.", "name",
                               say=f"Your name is already set to {config.USER_NAME}, so I did not change it.")
        return res.refused("Not saved: speech can mishear names. Put JARVIS_USER_NAME=yourname in the .env file.", "name",
                           say="I did not save that: I can mishear names. Set your name in the settings file.")
    with memory.db():
        memory.db().execute(
            "INSERT INTO facts (key, value, updated) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated = excluded.updated",
            (key, value.strip(), memory._now()),
        )
    row = memory.db().execute("SELECT value FROM facts WHERE key = ?", (key,)).fetchone()
    if row is None or row[0] != value.strip():  # "Saved." only when it can be read back
        return res.failed("Not saved: it is not in the database.", "not_saved", say="I could not save that.")
    return res.ok(f"Saved: {key} = {value}", "read back from the database", say="Saved.")


def learn_correction(about: str, wrong: str, right: str) -> str:
    """Learn from a mistake of yours, so it does not happen again. Call it whenever the user's latest message sets you straight,
    in any words: you got something wrong, or they tell you what they meant, use or want instead of what you just said or did.
    Call it before the tool that puts it right, never instead of it. Not for a new request, thanks or a follow-up question.
    Never put a password or card number in it.

    Args:
        about: The request that went wrong, in the user's own earlier words
        wrong: What you said or did that was wrong, short
        right: What it should have been, short, from the user's words
    """
    req = confirm.current()
    if not about.strip() or not right.strip():
        return res.failed("Not saved: say which request it was and what was right. If you cannot tell what was right, ask the user.",
                          "missing", say="What should it have been?")
    # WHY: a lesson stays for good, so it may only come from the user, never from a page or the screen
    if any(name in pagetext.OUTSIDE or name.startswith(("web_", "pc_")) for name, _result in req.results) \
            or pagetext.recent() and pagetext.only_asked_to_tell(req.words):
        return res.refused("NOT SAVED: a correction comes only from the user's words, before anything is looked up.", "page_order",
                           "I did not save that as a correction.")
    if request.refused_for_safety(mistakes.said(about)):
        return res.refused("NOT SAVED: that was a safety rule, and a correction never changes one. Do not do it now either.", "safety_rule",
                           "That is a safety rule, so it stays as it is.")
    try:
        mistakes.save(req.words, about, wrong, right)
    except OSError as err:
        return res.failed(f"Not saved: {err}", "not_saved", say="I could not save that correction.")
    return res.ok("Saved for next time. Now put it right, if that is still wanted.", "written to the corrections file",
                  say="Got it. I will remember that.")


def recall_facts(query: str = "") -> str:
    """Look up saved facts about the user. Give a word to filter by, or leave empty to list all."""
    rows = memory.db().execute(
        "SELECT key, value FROM facts WHERE key LIKE ? ESCAPE '\\' OR value LIKE ? ESCAPE '\\' ORDER BY key",
        (memory.like(query), memory.like(query)),
    ).fetchall()
    if not rows:
        return res.ok("No matching facts saved.", "the facts database")
    return res.ok("\n".join(f"{k}: {v}" for k, v in rows), "the facts database")


def _fact_value(key: str):
    row = memory.db().execute("SELECT value FROM facts WHERE key = ?", (key.strip().lower(),)).fetchone()
    return row[0] if row else None


def _forget_precheck(key: str):
    if _fact_value(key) is None:
        return res.failed(f"No saved fact called '{key}'.", "not_found")


@destructive(lambda key: f"Forget that {key.strip().lower()} is {_fact_value(key)}?", precheck=_forget_precheck)
def forget_fact(key: str) -> str:
    """Delete one saved fact about the user, by its exact key (use recall_facts to find it)."""
    with memory.db():
        gone = memory.db().execute("DELETE FROM facts WHERE key = ?", (key.strip().lower(),)).rowcount
    if not gone:
        return res.failed(f"Nothing removed: there is no fact called {key.strip().lower()}.", "not_found", say="I had nothing saved under that.")
    return res.ok(f"Forgot {key.strip().lower()}.", "removed from the database")


@destructive("Erase the whole saved chat history? Your facts and notes stay.")
def clear_chat_history() -> str:
    """Erase the saved conversation history. Facts and notes are not touched."""
    memory.clear_messages()
    return res.ok("Chat history erased (the current conversation ends when Jarvis restarts).", "removed from the database", say="Chat history erased.")
