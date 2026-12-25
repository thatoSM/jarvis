"""Hears you while he is still talking, on this PC only, so a new chess move can cut him off. The Live line stays muted:
nothing here is sent to Google."""
import numpy as np

VOICED = 0.5  # the voice detector's score that counts as speech
PAUSE_BLOCKS = 3  # quiet 128 ms blocks that end a sentence
MAX_BLOCKS = 40  # about 5 s: with speakers his own voice may leave no pause


class TalkOver:
    def __init__(self, vad, on_sentence):
        self.vad, self.on_sentence = vad, on_sentence
        self.blocks, self.quiet = [], 0

    def feed(self, pcm: bytes, listen: bool):
        """One block of 16 kHz PCM. `listen`: he is talking and the line is muted."""
        if not listen:
            self._end()  # he has finished: what was caught so far is still checked
            return
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        voiced = any(float(self.vad.process(x[i:i + 512])) >= VOICED for i in range(0, len(x) - 511, 512))
        if not voiced and not self.blocks:
            return
        self.blocks.append(pcm)
        self.quiet = 0 if voiced else self.quiet + 1
        if self.quiet >= PAUSE_BLOCKS or len(self.blocks) >= MAX_BLOCKS:
            self._end()

    def _end(self):
        blocks, self.blocks, self.quiet = self.blocks, [], 0
        if len(blocks) >= 3:  # shorter than 0.4 s is a click, not a move
            self.on_sentence(b"".join(blocks))
