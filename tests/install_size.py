"""Prints how big this install is, part by part (for the Install size workflow; run after setup.ps1)."""
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis import packs  # noqa: E402


def main(label):
    lines, total = [f"### {label} install", "| Part | Size |", "|---|---|"], 0
    for key, part in packs.PARTS.items():
        used = packs.size(key)
        if used:
            lines.append(f"| {part[0]} | {packs.gb(used)} |")
            total += used
    lines.append(f"| **Total (Jarvis's own files)** | **{packs.gb(total)}** |")
    app = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"
    if app.is_dir():
        lines.append(f"| Ollama app (separate, free) | {packs.gb(packs._bytes(app))} |")
    if os.environ.get("FREE_BEFORE"):
        lines.append(f"| Drive C space used since before setup (includes pip's cache) | {packs.gb(int(os.environ['FREE_BEFORE']) - shutil.disk_usage('C:/').free)} |")
    text = "\n".join(lines)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text + "\n\n")


if __name__ == "__main__":
    main(sys.argv[1])
