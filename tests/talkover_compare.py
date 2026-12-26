"""Can you talk over him without him hearing himself? A room is made from two Piper voices: his answer comes out of the speakers
and back into the microphone with an echo, and you say something in the middle of it.

    python tests/talkover_compare.py HIS_VOICE.onnx YOUR_VOICE.onnx

`echo` is how loud he is at the microphone. 0.006 was measured on the owner's PC; 0.6 is a speaker right next to the microphone."""
import sys
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
from boost_compare import NOISE, RATE, errors, speak, words  # noqa: E402
from jarvis.echo import TalkOver  # noqa: E402

BLOCK, LIFT = 2048, 8.0
HIM = ("The weather tomorrow is sunny with a high of twenty nine degrees and a light wind from the north. I have opened the page for you. "
       "The video was uploaded an hour ago and has two million views. Would you like me to play it now, or shall I keep looking for the "
       "longer one you asked about earlier today?")
YOU = ("No wait, stop that and open the other video instead.", "Actually make it three o'clock and not two.", "Hang on, what did you say about the wind?")


def room(delay, rng):
    n = int(0.3 * RATE)
    tail = rng.normal(0, 1, n) * np.exp(-6.9 * np.arange(n) / (0.2 * RATE)) * 0.3
    tail[0] = 1
    return np.concatenate([np.zeros(int(delay * RATE)), tail / np.sqrt((tail ** 2).sum())])


def main():
    from faster_whisper import WhisperModel
    from piper import PiperVoice
    from silero_vad_lite import SileroVAD
    his, your = (PiperVoice.load(p) for p in sys.argv[1:3])
    whisper = WhisperModel("small.en", device="cpu", compute_type="int8")
    rng, him = np.random.default_rng(3), speak(his, HIM)
    him = np.concatenate([him, np.zeros(2 * RATE)])
    print("| Echo | You | His voice let through | You start to be heard after | Word errors in what you said |\n|---|---|---|---|---|")
    for gain in (0.006, 0.05, 0.2, 0.6):
        for level in (0.0, 0.007, 0.03):
            leaked, first, wrong, count = 0, [], 0, 0
            for number, text in enumerate(YOU[:1] if not level else YOU):
                you, start = speak(your, text), 6 * RATE
                mic = np.convolve(him, room((0.05, 0.15, 0.25)[number], rng))[:len(him)] * gain + rng.normal(0, NOISE, len(him))
                if level:
                    mic[start:start + len(you)] += you / np.sqrt(np.mean(you ** 2)) * level
                pcm, far = ((np.clip(x, -1, 1) * 32767).astype(np.int16) for x in (mic, him))
                talk, sent, heard = TalkOver(SileroVAD(RATE)), [], None
                for at in range(0, len(pcm) - BLOCK, BLOCK):
                    talk.played(far[at:at + BLOCK], RATE)
                    out = talk.feed(pcm[at:at + BLOCK], True, LIFT)
                    if out and level and start - RATE < at < start + len(you) + RATE:
                        heard = heard or at + BLOCK
                    elif out:
                        leaked += len(out)
                    sent += out
                if level:
                    first.append((heard - start) / RATE if heard else 9.9)
                    got = " ".join(s.text for s in whisper.transcribe(np.concatenate(sent or [pcm[:BLOCK]]).astype(np.float32) / 32768.0,
                                                                      beam_size=5, language="en")[0])
                    wrong, count = wrong + errors(words(text), words(got)), count + len(words(text))
            print(f"| {gain} | {level or 'silent'} | {leaked * BLOCK / RATE:.1f} s | {f'{max(first):.2f} s' if first else ''} | "
                  f"{f'{100 * wrong / count:.0f}%' if count else ''} |", flush=True)


if __name__ == "__main__":
    main()
