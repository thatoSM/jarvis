"""Example plugin that asks for files. "Turn on the shopping plugin", then "add milk with the shopping plugin".
DATA_DIR is given to every plugin: data\\plugin-data, the one place inside Jarvis's folder it may write."""
import pathlib
import re

PLUGIN = {"name": "shopping", "what": "Keeps a shopping list in one text file.", "permissions": ["files"]}


def run(text: str) -> str:
    path = pathlib.Path(DATA_DIR) / "shopping.txt"  # noqa: F821
    items = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    text = text.strip().rstrip(".!?")
    if re.match(r"(?i)(clear|empty)\b", text):
        path.unlink(missing_ok=True)
        return "The shopping list is empty now."
    added = re.match(r"(?i)add\s+(.+?)(\s+to\b.*)?$", text)
    if added:
        items.append(added[1])
        path.write_text("\n".join(items) + "\n", encoding="utf-8")
        return f"Added {added[1]}."
    return "Your list: " + ", ".join(items) + "." if items else "The shopping list is empty."
