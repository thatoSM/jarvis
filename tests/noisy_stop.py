"""Replay of realuse noisy_talk_over: "Hey Jarvis, stop." over a video, the same two Piper voices and levels, no Gemini.

Prints the wake model's scores and what Whisper writes, clean and over the video. Needs the voices in voices/."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis import bargein, config, wordstop  # noqa: E402
from jarvis.humantest import audio, realuse  # noqa: E402


def main():
    import openwakeword.utils
    from openwakeword.model import Model
    from faster_whisper import WhisperModel
    openwakeword.utils.download_models(model_names=["hey_jarvis"])
    wake = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    whisper = WhisperModel("small.en", device="cpu", compute_type="int8")
    people = audio.People("voices")
    video = audio.set_rms(people.say(realuse.VIDEO_OVER, people.names[1]), 0.02)
    failed = []
    for label, level, over in (("clean", 0.03, False), ("over the video", 0.03, True), ("video alone", 0.0, True)):
        you = audio.set_rms(people.say("Hey Jarvis, stop.", people.names[0]), level) if level else np.zeros(16000, np.float32)
        clip = realuse.under_video(you, video) if over else np.concatenate([np.zeros(24000, np.float32), you, np.zeros(16000, np.float32)])
        wake.reset()
        stop = bargein.WakeInterrupt(lambda chunk: wake.predict(chunk)["hey_jarvis"], wake.reset)
        scores, fired = [], None
        inner = stop.predict
        stop.predict = lambda chunk: scores.append(float(inner(chunk))) or scores[-1]
        for at in range(0, len(clip) - 511, 512):
            if stop.feed(clip[at:at + 512]) and fired is None:
                fired = at / 16000
        top = int(np.argmax(scores))
        print(f"{label}: best score {max(scores):.2f} at {top * 0.08:.2f} s, fired {fired}, "
              f"blocks over {config.INTERRUPT_CHECK}: {[round(s, 2) for s in scores if s >= config.INTERRUPT_CHECK]}")
        # what the Whisper backup would be given: 2.4 s ending half a second after your words
        end = 24000 + len(you) + 8000  # both clips start your words 1.5 s in
        window = clip[max(0, end - bargein.CHECK_FRAMES * 512):end]
        segments, _info = whisper.transcribe(window, language="en", beam_size=1)
        text = " ".join(s.text.strip() for s in segments)
        reason = wordstop.decide_mixed(text, "", strong=False)
        print(f"{label}: Whisper wrote {text!r} -> {reason}")
        stopped = fired is not None or reason is not None
        if stopped != (level > 0):
            failed.append(label)
    # what can hear you at all: quieter video, and Whisper told which words matter
    you = audio.set_rms(people.say("Hey Jarvis, stop.", people.names[0]), 0.03)
    for level in (0.02, 0.014, 0.01, 0.005):
        clip = realuse.under_video(you, audio.set_rms(video, level))
        wake.reset()
        pcm = (np.clip(clip, -1, 1) * 32767).astype(np.int16)
        best = max(float(wake.predict(pcm[at:at + 1280])["hey_jarvis"]) for at in range(0, len(pcm) - 1279, 1280))
        print(f"level {level}: best score {best:.2f}")
        for tail in (0.2, 0.8):
            end = 24000 + len(you) + int(tail * 16000)
            for seconds in (1.5, 2.4):
                window = clip[max(0, end - int(seconds * 16000)):end]
                for kind, extra in (("plain", {}), ("told", {"hotwords": "Hey Jarvis, stop."})):
                    segments, _info = whisper.transcribe(window, language="en", beam_size=5, **extra)
                    print(f"level {level}: Whisper wrote ({kind}, {seconds} s, +{tail}) {' '.join(x.text.strip() for x in segments)!r}")
    for kind, extra in (("told, video alone", {"hotwords": "Hey Jarvis, stop."}),):
        for at in range(0, len(video) - 24000, 24000):
            segments, _info = whisper.transcribe(video[at:at + 38400], language="en", beam_size=5, **extra)
            print(f"Whisper wrote ({kind}, at {at / 16000:.1f} s) {' '.join(x.text.strip() for x in segments)!r}")
    print("FAILED: " + ", ".join(failed) if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
