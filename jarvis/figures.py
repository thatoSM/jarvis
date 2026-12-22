"""Numbers in an answer: read them (digits or words), work out a transformed function's domain and range with plain
arithmetic, and check that what is about to be spoken has the same numbers as the screen reader's answer."""
import re
from fractions import Fraction

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORD = re.compile(rf"\b(?:(?:{'|'.join(_TENS)})(?:[- ](?:{'|'.join(_ONES[1:10])}))?|{'|'.join(_ONES)})\b")
_FOUND = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?|\d+(?:\.\d+)?")


def _plain(text) -> str:
    return re.sub("[\u2212\u2013\u2014]", "-", str(text or "").lower())


def numbers(text) -> list:
    """Every number in `text`, in order. "negative fifteen", "minus 15" and "-15" are all -15; the "-" in "4-9" is not a sign."""
    def value(m):
        return str(sum(_TENS.get(w, _ONES.index(w) if w in _ONES else 0) for w in re.split(r"[- ]", m.group(0))))
    text = _WORD.sub(value, _plain(text))
    text = re.sub(r"(\d) point (\d)", r"\1.\2", text)
    text = re.sub(r"\b(?:negative|minus)\s+(?=\d)", "-", text)
    return [float(n) for n in _FOUND.findall(text)]


def same_numbers(spoken: str, need: list, known: list) -> bool:
    """True when `spoken` has the answer's numbers (`need`) in order and no number the screen reader never mentioned."""
    said = numbers(spoken)
    rest = iter(said)
    if not all(any(n == s for s in rest) for n in need):
        return False
    # "x minus 3" reads as -3, and "one" is also an ordinary word
    return all(s in known or (s < 0 and -s in known) or s == 1 for s in said)


# ---------- g(x) = a f(bx + c) + d ----------
_NUM = r"\(?\s*(?:\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*\)?"
_INTERVAL = rf"\D{{0,25}}?\[\s*([+-]?\s*{_NUM})\s*[,;]\s*([+-]?\s*{_NUM})\s*\]"
_RULE = re.compile(r"g\s*\(\s*x\s*\)\s*=\s*([^=\n]*?)f\s*\(([^()]*)\)([^\n]*)")
_BEFORE = re.compile(rf"^\s*(?:(?P<d>[+-]?\s*{_NUM})\s*(?=[+-]))?\s*(?P<sign>[+-])?\s*(?P<k>{_NUM})?\s*[*\u00b7\u00d7]?\s*$")
_INSIDE = re.compile(rf"^\s*(?P<sign>[+-])?\s*(?P<k>{_NUM})?\s*x\s*(?P<c>[+-]\s*{_NUM})?\s*$")
_FLIPPED = re.compile(rf"^\s*(?P<c>{_NUM})\s*-\s*(?P<k>{_NUM})?\s*x\s*$")
# after f(...): nothing but "+ d", then the end of the formula. Anything else (a square, "/2") is not understood.
_AFTER = re.compile(rf"^\s*(?P<d>[+-]\s*{_NUM})?\s*(?:$|[.;,](?!\d)|(?:find|what|state|determine|write|give)\b)")


def _number(text, default=0):
    text = re.sub(r"[\s()]", "", text or "")
    return Fraction(text) if text else Fraction(default)


def transformed(question: str):
    """((domain low, high), (range low, high)) of g, worked out from the question as read. None when it is not this kind."""
    text = _plain(question).replace("$", "").replace("\\left", "").replace("\\right", "").replace("\\cdot", "*")
    rule = _RULE.search(text)
    domain = re.search("domain" + _INTERVAL, text)
    values = re.search("range" + _INTERVAL, text)
    if not (rule and domain and values):
        return None
    before, inside, after = _BEFORE.match(rule[1]), _INSIDE.match(rule[2]), _AFTER.match(rule[3])
    flipped = _FLIPPED.match(rule[2])
    if not (before and after and (inside or flipped)):
        return None
    try:
        a = _number(before["k"], 1) * (-1 if before["sign"] == "-" else 1)
        d = _number(before["d"]) + _number(after["d"])
        if inside:
            b, c = _number(inside["k"], 1) * (-1 if inside["sign"] == "-" else 1), _number(inside["c"])
        else:
            b, c = -_number(flipped["k"], 1), _number(flipped["c"])
        if not a or not b:
            return None
        xs = sorted((_number(domain[i]) - c) / b for i in (1, 2))
        ys = sorted(a * _number(values[i]) + d for i in (1, 2))
    except (ValueError, ZeroDivisionError):
        return None
    return tuple(xs), tuple(ys)


def show(value) -> str:
    return str(value.numerator) if value.denominator == 1 else f"{float(value):g}"


def has_pair(answer: str, pair) -> bool:
    said, want = numbers(answer), [float(v) for v in pair]
    return any(said[i:i + 2] == want for i in range(len(said) - 1))
