"""What a tool answers with: the text for the model, plus a STATUS, a reason and what was checked.

Code decides from the status, never from how the sentence is worded. A tool that returns a plain string has said nothing about
how it went, so it counts as unconfirmed."""
import re

OK, FAILED, PARTIAL, UNCONFIRMED, REFUSED, ASKED = "ok", "failed", "partial", "unconfirmed", "refused", "asked"
STATUSES = (OK, FAILED, PARTIAL, UNCONFIRMED, REFUSED, ASKED)

# the sentence you hear when the tool's own first sentence is not fit to be said aloud
_PLAIN = {OK: "Done.", FAILED: "That did not work.", PARTIAL: "I only did part of that: it stopped before the end.",
          UNCONFIRMED: "I could not confirm that it worked, so it may not have.", REFUSED: "I did not do that.",
          ASKED: "Which one did you mean?"}
_NOT_FOR_EARS = re.compile(r"pc_|tell the user|ask the user|not run|wrong arguments|_", re.I)


class Result(str):
    """A str (the model reads it as before) that also carries how it went."""

    def __new__(cls, text, status, reason="", checked="", say=""):
        self = super().__new__(cls, text)
        assert status in STATUSES, status
        self.status, self.reason, self.checked, self._say = status, reason, checked, say
        return self

    def __getnewargs__(self):  # so a copy (the Gemini SDK copies its history) keeps the status
        return str(self), self.status, self.reason, self.checked, self._say

    @property
    def say(self) -> str:
        """One sentence that may be said to the user about this result."""
        if self._say:
            return self._say
        if self.status == REFUSED:  # WHY: a refusal's text is an order to the model ("...whatever the transcript says"), not speech
            return _PLAIN[REFUSED]
        line = str(self).split("\n", 1)[0].strip()
        if self.status == OK:
            return line if line and len(line) < 140 and not _NOT_FOR_EARS.search(line) else _PLAIN[OK]
        if self.status in (PARTIAL, UNCONFIRMED):
            return _PLAIN[self.status]  # their first line usually says what WAS sent: the doubt is what matters
        first = re.split(r"(?<=[.!?])\s", line)[0]
        return first if first and len(first) <= 160 and not _NOT_FOR_EARS.search(first) else _PLAIN[self.status]

    def with_text(self, text):
        """The same outcome with more (or other) words for the model."""
        other = Result(text, self.status, self.reason, self.checked, self._say)
        for mark in ("save_step", "close_step"):  # what the call proved goes with it
            if getattr(self, mark, False):
                setattr(other, mark, True)
        return other


def ok(text, checked, say=""):
    return Result(text, OK, "", checked, say)


def failed(text, reason, checked="", say=""):
    return Result(text, FAILED, reason, checked, say)


def partial(text, reason, checked="", say=""):
    return Result(text, PARTIAL, reason, checked, say)


def unconfirmed(text, reason, checked="", say=""):
    return Result(text, UNCONFIRMED, reason, checked, say)


def refused(text, reason, say=""):
    return Result(text, REFUSED, reason, "nothing was changed", say)


def asked(question_text, say=""):
    return Result(question_text, ASKED, "needs your answer", "nothing was changed", say)


def plain(status) -> str:
    return _PLAIN[status]


def of(value) -> Result:
    """`value` as a Result. A plain string never said how it went."""
    if isinstance(value, Result):
        return value
    return Result(str(value), UNCONFIRMED, "no status", "nothing was checked")


def bad(value) -> bool:
    """True when the action cannot be called done."""
    return of(value).status in (FAILED, PARTIAL, UNCONFIRMED, REFUSED)
