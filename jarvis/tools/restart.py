"""Lets you say "restart yourself" so a fresh Jarvis runs the new code. Asks yes/no first (it ends the conversation)."""
from .. import codewatch, confirm
from .. import result as res


@confirm.destructive("Shall I restart now? This ends our conversation and starts again with the newest code.")
def restart_jarvis() -> str:
    """Restart Jarvis so he runs the newest code on disk. Use when the user says restart yourself, reload, or update yourself."""
    codewatch.restart_soon()
    return res.ok("Restarting in a few seconds. Say only that you are restarting, nothing else.", "the restart is scheduled", say="Restarting now.")
