"""Facts with no internet: which questions need a source, sums done exactly, and things nobody can know offline."""
import re

LABEL = "From memory, not checked: "
NO_LIVE_NEWS = "I'm offline, so I can't know that: news, weather, scores and prices need the internet."
_LEAD = r"^\W*(?:(?:hey )?jarvis\W+)?(?:(?:please|so|ok(?:ay)?|and|can you|could you)\W+)*"
_ASKS = re.compile(_LEAD + r"(?:who|what|when|where|why|how|which|is|are|was|were|did|does|do|can|since|tell me (?:about|who|what|when|where|why|how)"
                   r"|explain|define|describe|name)\b", re.I)
_PERSONAL = re.compile(r"\b(?:i|i'm|my|me|we|our|your|yourself|you're|timers?|notes?|time is it|the time|the date|offline)\b", re.I)
_ADMITS = re.compile(r"\b(?:i (?:do not|don't) (?:know|have)|i(?:'m| am) not sure|i can(?:'t|not)|no way (?:for me )?to know)\b", re.I)
_LIVE = re.compile(r"\b(?:weather|forecast|news|headlines|score of|who(?:'s| is) winning|price of|exchange rate|load ?shedding|"
                   r"traffic)\b", re.I)


def is_fact_question(text: str) -> bool:
    """A question about the world (not about you, this PC or small talk like "how are you")."""
    text = text or ""
    return bool(_ASKS.search(text)) and not _PERSONAL.search(text) and not re.search(r"\bhow are (?:you|things)\b|\b(?:do|can|did|are|were) you\b", text, re.I)


def label(answer: str) -> str:
    """"From memory, not checked: ..." unless the answer already says it does not know."""
    if not answer or answer.startswith(LABEL) or _ADMITS.search(answer):
        return answer
    return LABEL + answer


def needs_live_news(text: str) -> bool:
    return bool(_LIVE.search(text or "") and re.match(r"(?:what|how|who|is|will|tell me|give me|read me|check)\b", text))


_NUMBER = r"(-?\d+(?:[.,]\d+)?)"
_SUM = re.compile(_LEAD + r"(?:what(?:'s| is)|calculate|work out|how much is)\s+" + _NUMBER +
                  r"\s*(plus|\+|minus|-|times|multiplied by|x|\*|divided by|/|over|percent of|% of)\s*" + _NUMBER + r"\s*[?.!]*$", re.I)


def arithmetic(text: str):
    """"What is 12 times 7?" -> "84.". None when it is not one plain sum."""
    m = _SUM.match(text or "")
    if not m:
        return None
    a, b = float(m.group(1).replace(",", ".")), float(m.group(3).replace(",", "."))
    op = m.group(2).lower()
    if op in ("plus", "+"):
        value = a + b
    elif op in ("minus", "-"):
        value = a - b
    elif op in ("times", "multiplied by", "x", "*"):
        value = a * b
    elif op in ("percent of", "% of"):
        value = a / 100 * b
    elif b == 0:
        return "You cannot divide by zero."
    else:
        value = a / b
    return f"{round(value, 4):g}." if abs(value) < 1e15 else None
