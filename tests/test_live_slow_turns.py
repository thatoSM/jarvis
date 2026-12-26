"""The slow turns in the PC log of 26 Dec: a long line was read to silence before one word of it was played."""
import asyncio
import unittest
from types import SimpleNamespace as NS

from jarvis import reader

LINE = "The camera is on. The camera parts are not installed yet."


class Session:
    def __init__(self, parts, played):
        self.parts, self.played, self.seen = parts, played, []

    async def send_realtime_input(self, **kw):
        pass

    async def receive(self):
        for i, (words, sound) in enumerate(self.parts):
            self.seen.append(list(self.played))  # what you had heard before this message arrived
            content = NS(output_transcription=NS(text=words), sound=sound, turn_complete=i == len(self.parts) - 1)
            yield NS(server_content=content)


def read(parts):
    played = []
    line_reader = reader.LineReader(None, lambda content: [content.sound], lambda: 0.0)
    line_reader.session = session = Session(parts, played)
    said = asyncio.run(line_reader._once(LINE, played.append, lambda *_: None))
    return said, played, session.seen


class LineInPieces(unittest.TestCase):
    def test_you_hear_the_start_before_the_line_is_finished(self):
        said, played, seen = read([("The camera is on.", b"a"), (" The camera parts are", b"b"), (" not installed yet.", b"c")])
        self.assertTrue(said)
        self.assertEqual(seen[1], [b"a"])
        self.assertEqual(played, [b"a", b"b", b"c"])

    def test_wrong_words_are_never_played(self):
        said, played, _ = read([("The camera is off.", b"a"), (" All good.", b"b")])
        self.assertFalse(said)
        self.assertEqual(played, [])

    def test_it_stops_at_the_first_wrong_words(self):
        said, played, _ = read([("The camera is on.", b"a"), (" Everything works fine.", b"b")])
        self.assertTrue(said)  # part was heard: not read a second time from the top
        self.assertEqual(played, [b"a"])

    def test_three_words_at_least(self):
        self.assertFalse(reader.said_so_far(LINE, "The camera"))
        self.assertTrue(reader.said_so_far(LINE, "The camera is"))


if __name__ == "__main__":
    unittest.main()
