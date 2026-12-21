"""Keeps raw tool names (pc_look, open_app...) out of what Jarvis says. A small model sometimes
writes a tool name as plain text instead of calling it; reading that aloud is wrong, and worse,
the sentences after it claim an action that never ran."""
import re

_NAME = re.compile(r"\b(?:pc_[a-z_]+|[a-z]+(?:_[a-z]+)+)\b")


def _tool_names() -> set:
    from .tools import ALL_TOOLS  # imported late: tools import config, and this module is tiny
    return {f.__name__ for f in ALL_TOOLS} | {"pc_look", "pc_click", "pc_type", "pc_press", "pc_scroll", "pc_wait", "pc_wait_for", "pc_steps"}


def mentions_tool(text: str) -> bool:
    names = _tool_names()
    return any(m.group(0) in names or m.group(0).startswith("pc_") for m in _NAME.finditer(text or ""))


def scrub(text: str) -> str:
    """Remove raw tool names from text that is about to be spoken."""
    names = _tool_names()
    cleaned = _NAME.sub(lambda m: "" if m.group(0) in names or m.group(0).startswith("pc_") else m.group(0), text or "")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n", "\n", cleaned)).strip()
