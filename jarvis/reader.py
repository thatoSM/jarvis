"""ONE VOICE: every line this PC has to say during a Live conversation (chess, command answers, yes/no questions, timers,
warnings) is read out by the normal Live voice, word for word.

It uses a second Live connection with the same voice, so a line can be read while the main connection is busy (waiting for a
tool, or for your yes/no). The words he actually says are checked against the line before you hear them."""
import asyncio
import difflib
import re

from . import chesstalk, identity

_ASK = 'Read this line aloud exactly as written, and say nothing else: "{line}"'
SYSTEM = "You read lines aloud. Say exactly the line you are given, word for word, adding and leaving out nothing."
_EXACT = re.compile(r"knight|bishop|rook|queen|king|pawn|[a-h][1-8]|\d+|brilliant|great|best|good|inaccuracy|mistake|blunder|missed|"
                    r"takes|back|check|mate|castle|side|not|no|yes|on|off")


def _words(text: str) -> list:
    t = chesstalk.normalise(text)
    t = re.sub(r"\b(queen|king)side\b", r"\1 side", t)
    t = re.sub(r"(?<=\d)\s*(?:point|[.:])\s*(?=\d)", " ", t)
    return re.findall(r"[a-z0-9]+", t.replace("'", ""))


def said_so_far(line: str, heard: str) -> bool:
    """Is what has been heard the start of the line, word for word? Three words at least, or one odd word would open the gate."""
    said = _words(heard)
    return len(said) >= 3 and _words(line)[:len(said)] == said


def same(line: str, heard: str) -> bool:
    """Did he say this line? Piece names, squares, labels and numbers must be exactly the same, in the same order."""
    a, b = _words(line), _words(heard)
    # WHY: Google's transcript sometimes drops spaces ("d5is"). The digit groups must still match, or "1.5" would pass as "15".
    if "".join(a) == "".join(b) and re.findall(r"\d+", " ".join(a)) == re.findall(r"\d+", " ".join(b)):
        return True
    if [w for w in a if _EXACT.fullmatch(w)] != [w for w in b if _EXACT.fullmatch(w)]:
        return False
    return difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio() >= 0.85


class NotSaid(Exception):
    """Google could not read it (down, not started in time, or wrong twice): the local voice says it."""


class LineReader:
    """connect(): an async context manager for one Live session set up to read aloud (see live.reader_config)."""

    def __init__(self, connect, make_audio, clock, start_within=3.0, finish_within=30.0):
        self.connect, self.make_audio, self.clock = connect, make_audio, clock
        self.start_within, self.finish_within = start_within, finish_within
        self.cm = self.session = None
        self._opening = asyncio.Lock()
        self.marks = {}  # seconds after the line was asked for: "sound" (Google's first) and "checked" (you start to hear it)

    async def open(self):
        async with self._opening:
            if self.session is None:
                cm = self.connect()
                self.session = await cm.__aenter__()
                self.cm = cm

    async def close(self):
        cm, self.cm, self.session = self.cm, None, None
        if cm is not None:
            try:
                await asyncio.wait_for(cm.__aexit__(None, None, None), 2.0)
            except Exception:
                pass

    async def read(self, line: str, play, say=print):
        """Read `line`, handing its sound to play(bytes). Raises NotSaid; nothing wrong is ever played."""
        line = identity.show(line)
        for attempt in (1, 2):
            try:
                if await self._once(line, play, say):
                    return
            except asyncio.CancelledError:
                await self.close()
                raise
            except Exception as err:
                await self.close()
                if attempt == 2:
                    raise NotSaid(f"{type(err).__name__}: {str(err)[:100]}") from err
        raise NotSaid("he read it wrong twice")

    async def _once(self, line, play, say) -> bool:
        began = self.clock()
        self.marks = {}
        await asyncio.wait_for(self.open(), self.start_within)
        await self.session.send_realtime_input(text=_ASK.format(line=line.replace('"', "'")))
        stream = self.session.receive().__aiter__()
        held, heard, playing = [], "", False
        while True:
            limit = self.finish_within if (held or heard or playing) else max(0.01, self.start_within - (self.clock() - began))
            try:
                msg = await asyncio.wait_for(stream.__anext__(), limit)
            except StopAsyncIteration:
                break
            content = getattr(msg, "server_content", None)
            if content is None:
                continue
            spoken = getattr(content, "output_transcription", None)
            heard += spoken.text if spoken is not None and spoken.text else ""
            sound = self.make_audio(content)
            if sound:
                self.marks.setdefault("sound", self.clock() - began)
            held += sound
            # WHY piece by piece: waiting for the whole line kept you in silence for 4-10 s (PC log, 26 Dec)
            whole = same(line, heard) or (playing and len(_words(heard)) > len(_words(line)) + 1)
            if held and (whole or said_so_far(line, heard)):
                if not playing:
                    playing = True
                    self.marks["checked"] = self.clock() - began
                if len(_words(heard)) <= len(_words(line)) + 1:  # he goes on after the line: that is not played
                    for data in held:
                        play(data)
                held = []
            if getattr(content, "turn_complete", False):
                break
        if held and playing:
            say(f"(live: reading stopped before the end, at {heard.strip()[-60:]!r})")
        if not playing:
            say(f"(live: not playing his reading {heard.strip()[:200]!r}: the line is {line[:200]!r})")
        return playing
