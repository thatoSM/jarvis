"""Your yes or no, caught from the first moment.

WHY (the PC, 28 December): talking over the question stopped it, about a third of a second of your answer was handed on, the
microphone was closed and opened again, and the rest of the word was gone. Here ONE microphone stream is open from before the
question starts until your answer ends, so nothing falls between two recordings."""
from collections import deque

from . import bargein

STEP = bargein.FRAME_SECONDS  # 32 ms
LEAD = 10  # frames kept from before your voice began (0.3 s): the start of a short word is soft
END_QUIET = 0.7  # this much quiet after your voice ends the answer
MAX_ANSWER = 8.0
SPEECH = 0.5  # the voice detector's score that counts
NOT_STARTED = 3.0  # a question that has not begun to play by now is not going to


def record(stream, speaker, vad, say_it, headphones=False, wait=10.0, lift=None, detector=None):
    """Say the question (`say_it`) with `stream` already open. Returns (frames of your answer, "" none; you spoke over him).
    With loudspeakers only what beats his own echo counts while he talks; with headphones his voice never reaches the mic."""
    detector = detector or bargein.BargeInDetector()
    vad.reset()
    say_it()
    ring = deque(maxlen=LEAD + detector.window)  # the newest frames, so the start of your word is never lost
    kept, over, started, elapsed, after, quiet, spoken, gaps = [], False, False, 0.0, 0.0, 0.0, 0, 0
    while True:
        block, _ = stream.read(bargein.BLOCK)
        frame = block.reshape(-1)
        elapsed += STEP
        talking = speaker.is_speaking()
        started = started or talking
        heard = lift(frame) if lift is not None else frame
        prob = float(vad.process(heard))
        voiced = prob >= SPEECH
        if not kept:
            ring.append(frame)
            if talking:
                if detector.feed(bargein.rms(frame), prob, 0.0 if headphones else speaker.playback_rms()):
                    speaker.interrupt()
                    over, kept, spoken = True, list(ring), detector.run
                continue
            if not started and elapsed < NOT_STARTED:
                continue
            after += STEP
            gaps = 0 if voiced else gaps + 1
            spoken = spoken + 1 if voiced else (spoken if gaps <= 3 else 0)
            if spoken >= 2:
                kept = list(ring)
            elif after >= wait:
                return [], False
            continue
        kept.append(frame)
        quiet = 0.0 if voiced else quiet + STEP
        if quiet >= END_QUIET or len(kept) * STEP >= MAX_ANSWER:
            return kept, over
