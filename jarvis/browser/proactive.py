"""One quiet offer about what is on your screen, as a small Windows notification. Ignore it and nothing happens.

It only reads the title of the window in front (no picture, no model, nothing leaves the PC). Never during a game, never on a
password, bank or chess page, at most one every 45 minutes, never twice for the same window."""
import re

from .. import chesspage, config, gamemode, gpumanager, sight

GAP = 45 * 60
STAYED = 30  # seconds the window must have been in front
OFFERS = (
    (r"\b(traceback|exception|error)\b.*(?:google chrome|edge|brave|terminal|powershell|visual studio code)", "I see an error. Say \"hey jarvis, help with this error\"."),
    (r"\.pdf\b", "Say \"hey jarvis, summarise this page\" and I will read this PDF."),
    (r"wikipedia", "Say \"hey jarvis, summarise this page\" for the short version."),
    (r"\b(takealot|amazon|makro|game\.co\.za)\b", "Say \"hey jarvis, compare prices for this\" and I will look."),
)


class Offers:
    def __init__(self):
        self.title, self.since, self.last, self.done = "", 0.0, float("-inf"), set()
        self.quiet_until = float("-inf")

    def look(self, title: str, now: float, busy: bool = False) -> str:
        """The offer to show now, or ""."""
        if busy:  # a conversation or a job is running: nothing is offered until a minute after it
            self.quiet_until = now + 60
        if title != self.title:
            self.title, self.since = title, now
        if now < self.quiet_until or now - self.since < STAYED or now - self.last < GAP or title in self.done or not title:
            return ""
        if sight.is_sensitive(title) or chesspage.chess_title(title):
            return ""
        for pattern, text in OFFERS:
            if re.search(pattern, title, re.I):
                self.done.add(title)
                self.last = now
                return text
        return ""


def muted() -> bool:
    return not config.PROACTIVE or (config.DATA_DIR / "offers-off").exists()


def mute(off: bool) -> None:
    flag = config.DATA_DIR / "offers-off"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("off", encoding="utf-8") if off else flag.unlink(missing_ok=True)


def gaming() -> bool:
    return gamemode.active() or gamemode.game_running() or bool(gpumanager.game_running())
