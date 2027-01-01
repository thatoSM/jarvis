"""Temporary: can a keyword listener hear "Jarvis stop" over the video, and how fast."""
import sys
import time
from pathlib import Path

import numpy as np
import sherpa_onnx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis.humantest import audio, realuse  # noqa: E402

D = Path("sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01")
TAIL = "-epoch-12-avg-2-chunk-16-left-64.onnx"


def spot(kws, clip):
    s, at = kws.create_stream(), 0
    for at in range(0, len(clip), 512):
        s.accept_waveform(16000, clip[at:at + 512])
        while kws.is_ready(s):
            kws.decode_stream(s)
            if kws.get_result(s):
                return at / 16000
    return None


people = audio.People("voices")
say = lambda words, who, level: audio.set_rms(people.say(words, people.names[who]), level)
video = say(realuse.VIDEO_OVER, 1, 0.02)
you = say("Hey Jarvis, stop.", 0, 0.03)
quiet = np.zeros(16000, np.float32)
never = [video, say(realuse.VIDEO_ALONE, 1, 0.03), np.concatenate([quiet, say("Hey Travis, stop by the shop tonight.", 0, 0.03), quiet]),
         say("For forty years Thomas kept the light burning, and nobody could stop him. Jarvis never came up.", 0, 0.02)]
for score in (1.0, 2.0, 4.0):
    for threshold in (0.25, 0.1, 0.05, 0.02):
        Path("kw.txt").write_text("".join(f"{k} :{score} #{threshold}\n" for k in (
            "▁HE Y ▁JA R VI S ▁ST O P @stop", "▁JA R VI S ▁ST O P @stop2")), encoding="utf-8")
        kws = sherpa_onnx.KeywordSpotter(tokens=str(D / "tokens.txt"), encoder=str(D / f"encoder{TAIL}"), decoder=str(D / f"decoder{TAIL}"),
                                         joiner=str(D / f"joiner{TAIL}"), keywords_file="kw.txt", num_threads=1)
        began, heard, total = time.perf_counter(), [], 0.0
        for level in (0.02, 0.014, 0.01, 0.0):
            for shift in (0.0, 0.25, 0.5):
                words = np.concatenate([np.zeros(int(shift * 16000), np.float32), you])
                clip = np.concatenate([realuse.under_video(words, audio.set_rms(video, level) if level else video * 0), quiet])
                at = spot(kws, clip)
                total += len(clip) / 16000
                heard.append(f"{level}/{shift}:{'-' if at is None else round(at - 1.5 - shift, 2)}")
        false = [i for i, clip in enumerate(never) if spot(kws, np.concatenate([clip, quiet])) is not None]
        print(f"kws score {score} threshold {threshold}: {' '.join(heard)} | false stops {false} | took {time.perf_counter() - began:.1f} s")
