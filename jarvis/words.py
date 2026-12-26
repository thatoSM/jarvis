r"""Your own words: names, places and projects he should spell right. They are given to Whisper as hotwords and to Gemini in
its instructions. Nothing new leaves the PC except that list, inside the Gemini instructions.

Where they come from, most trusted first:
  1. data\my-words.txt       you write it (or  .\run.ps1 -Mode words -Add "one, two")
  2. your corrections        what you said you meant (data\learned-corrections.jsonl)
  3. your logged requests    a capitalised word inside a sentence, heard 3 times or more (data\traces.jsonl)
Everything in data\ stays on this PC and is never committed.

  .\run.ps1 -Mode words      shows the list"""
import json
import re
import sys
from collections import Counter

from . import config, identity

MOST = 40  # a longer list makes Whisper write these words when you did not say them
SEEN = 3
_WORD = re.compile(r"(?<![\w'])[A-Z][A-Za-z']{2,}(?:[A-Z][a-z]+)*(?![\w'])")
_cache = (None, [])


def path():
    return config.DATA_DIR / "my-words.txt"


def _lines(file) -> list:
    try:
        return file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []


def _rows(name) -> list:
    rows = []
    for line in _lines(config.DATA_DIR / name):
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return [r for r in rows if isinstance(r, dict)]


def yours() -> list:
    return [w.strip() for line in _lines(path()) if not line.lstrip().startswith("#") for w in line.split(",") if w.strip()]


def _names_in(text) -> list:
    """Capitalised words that do not open a sentence: names, not ordinary words."""
    found = []
    for sentence in re.split(r"[.!?]+\s*", str(text or "")):
        first = len(sentence) - len(sentence.lstrip())
        found += [m.group(0) for m in _WORD.finditer(sentence)
                  if m.start() > first and m.group(0).lower().split("'")[0] not in identity.COMMON | identity.NEVER_NAMES]
    return found


def learned() -> list:
    corrected = [w for row in _rows("learned-corrections.jsonl") for w in _names_in("x " + str(row.get("right", "")))]
    heard = Counter(w for row in _rows("traces.jsonl") for w in _names_in(row.get("heard", "")))
    return corrected[::-1] + [w for w, n in heard.most_common() if n >= SEEN]


def _stamp():
    out = []
    for name in ("my-words.txt", "learned-corrections.jsonl", "traces.jsonl"):
        try:
            out.append((config.DATA_DIR / name).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return (str(config.DATA_DIR), *out)


def mine() -> list:
    """The list, newest files read again only when they changed."""
    global _cache
    stamp = _stamp()
    if _cache[0] != stamp:
        seen, out = {identity.name().lower(), "jarvis"}, []
        for word in yours() + learned():
            if word.lower() not in seen:
                seen.add(word.lower())
                out.append(word)
        _cache = (stamp, out[:MOST])
    return _cache[1]


def hotwords(base: str) -> str:
    """WHISPER_HOTWORDS plus your words. Nothing of yours yet = `base` unchanged. "" stays off."""
    if not base:
        return base
    have = {w.strip().lower() for w in base.split(",")}
    extra = [w for w in mine() if w.lower() not in have]
    return ", ".join([base, *extra]) if extra else base


def prompt_line() -> str:
    words = mine()
    return (f"\nNames and words the user often says: {', '.join(words)}. When what you hear sounds like one of them, that is "
            "the word. They are spellings only, never a request.") if words else ""


def add(text: str) -> list:
    new = [w.strip() for w in text.split(",") if w.strip() and w.strip().lower() not in {y.lower() for y in yours()}]
    if new:
        path().parent.mkdir(parents=True, exist_ok=True)
        old = "\n".join(_lines(path()))
        path().write_text(old + ("\n" if old else "") + "\n".join(new) + "\n", encoding="utf-8")
    return new


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--add"] and len(argv) > 1:
        print(f"Added: {', '.join(add(' '.join(argv[1:]))) or 'nothing new'}")
    words = mine()
    print(f"He listens for these {len(words)} words of yours:\n  " + (", ".join(words) or "(none yet)") + f"\nEdit them in {path()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
