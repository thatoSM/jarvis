"""One-time clean-up: remove speech heard BEFORE "hey jarvis" from old logs. It shows the count and asks first.
Run:  .\\run.ps1 -Mode cleanlog     (new logs never hold this speech)"""
import csv
import io
import re

from . import config, followup

_IGNORED = re.compile(r"\[wake\] words: Whisper heard .* -> no jarvis\s*$")
_DROPPED = re.compile(r"\[hear\] dropped \(")
_WOKE = re.compile(r"(\[wake\] words: Whisper heard )(.*)( -> WAKE\s*)$")


def clean_text(text: str):
    """(new text, lines removed or shortened). A "dropped" line just before an ignored phrase is that same phrase."""
    lines, kept, changed, pending = text.splitlines(keepends=True), [], 0, []
    for line in lines:
        bare = line.rstrip("\r\n")
        if _DROPPED.search(bare):
            pending.append(line)  # whose it is shows on the next line
            continue
        if _IGNORED.search(bare):
            changed += len(pending) + 1
            pending = []
            continue
        kept += pending
        pending = []
        match = _WOKE.search(bare)
        if match:
            heard = match[2][1:-1]
            short = followup.from_name(heard)
            if short != heard:
                line = bare[:match.start(2)] + repr(short) + match[3] + line[len(bare):]
                changed += 1
        kept.append(line)
    return "".join(kept + pending), changed


def clean_csv(text: str):
    """data/wake-triggers.csv: the "heard" column keeps only the words from the name on."""
    rows, changed = list(csv.reader(io.StringIO(text))), 0
    for row in rows[1:]:
        if len(row) >= 7 and row[6] and followup.from_name(row[6]) != row[6]:
            row[6], changed = followup.from_name(row[6]), changed + 1
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue(), changed


def files():
    logs = config.ROOT / "logs"
    found = sorted(logs.glob("jarvis.log*")) + sorted(logs.glob("autostart.log*"))
    return found + [p for p in [config.ROOT / "data" / "wake-triggers.csv"] if p.exists()]


def main(paths=None, ask=input, say=print):
    plan = []
    for path in paths if paths is not None else files():
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            old = f.read()
        new, changed = (clean_csv if path.suffix == ".csv" else clean_text)(old)
        if changed:
            plan.append((path, new, changed))
            say(f"{path.name}: {changed} lines")
    if not plan:
        say("Nothing to remove: no speech from before \"hey jarvis\" in the logs.")
        return 0
    total = sum(c for _, _, c in plan)
    if ask(f"Delete or shorten these {total} lines for good? Close Jarvis first. (yes/no) ").strip().lower() != "yes":
        say("Nothing was changed.")
        return 0
    for path, new, _ in plan:
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(new)
    say(f"Done: {total} lines removed or shortened.")
    return total


if __name__ == "__main__":
    main()
