"""Reads the clock times in a sentence, spoken words included ("five past five" -> 5:05)."""
import re

_HOURS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_HOUR = r"(\d{1,2}|" + "|".join(_HOURS) + ")"
_PART = {"half": 30, "quarter": 15, "five": 5, "ten": 10, "twenty": 20, "twenty five": 25, "twenty-five": 25}


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_UNITS = "|".join(_ONES[1:10])
_NUMBER = rf"\b(?:(?:{'|'.join(_TENS)})(?:[- ](?:{_UNITS}))?|{'|'.join(_ONES)})\b"


def _digits(text):
    """"twenty-seven minutes past two" -> "27 minutes past 2", "fourteen twenty-five" -> "14:25", "two oh five" -> "2:05"."""
    def value(m):
        words = re.split(r"[- ]", m.group(0))
        return "~" + str(sum(_TENS.get(w, _ONES.index(w) if w in _ONES else 0) for w in words))
    text = re.sub(_NUMBER, value, text)
    text = re.sub(r"~(\d+)[ -](?:oh|o)[ -]~(\d)\b", r"\1:0\2", text)
    text = re.sub(r"~(\d+)[ -]~(\d\d)\b", r"\1:\2", text)
    return text.replace("~", "")


def times_said(answer):
    """Every clock time in the answer as (hour, minute, "am"/"pm"/"")."""
    text = _digits(answer.lower().replace("a.m.", "am").replace("p.m.", "pm"))
    found = [(int(h), int(m), half) for h, m, half in re.findall(r"\b([01]?\d|2[0-3])[:h. ]([0-5]\d)\s*(am|pm)?\b", text)]
    found += [(int(_HOURS.get(h, h)), 0, half) for h, half in re.findall(rf"\b{_HOUR} o'?clock\s*(am|pm)?", text)]
    for part, way, h in re.findall(rf"\b(half|quarter|\d{{1,2}})(?: minutes?)? (past|to) {_HOUR}\b", text):
        minutes, hour = _PART.get(part) or int(part), int(_HOURS.get(h, h))
        found.append((hour, minutes, "") if way == "past" else ((hour - 1) % 24, 60 - minutes, ""))
    if not found:
        found = [(int(h), 0, half) for h, half in re.findall(r"\b(\d{1,2})\s*(am|pm)\b", text)]
    return found


def exact(said, hour, minute) -> bool:
    """One (hour, minute, "am"/"pm"/"") from times_said is exactly this time of day. 12-hour and 24-hour both count."""
    h, m, half = said
    if m != minute:
        return False
    if half:
        return h % 12 + (12 if half == "pm" else 0) == hour
    return h % 24 == hour if h > 12 or h == 0 else h % 12 == hour % 12
