"""Replay of realuse noisy_talk_over: "Hey Jarvis, stop." over a video, the same two Piper voices and levels, no Gemini.

Prints the wake model's scores and what Whisper writes, clean and over the video. Needs the voices in voices/."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis import bargein, config, wordstop  # noqa: E402
from jarvis.humantest import audio, realuse  # noqa: E402


class Mic:
    def __init__(self, clip):
        self.clip, self.at, self.watcher = clip, 0, None

    def listen(self, _dtype):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, n):
        block, self.at = self.clip[self.at:self.at + n], self.at + n
        if self.at >= len(self.clip):
            self.watcher._stop.set()
        return np.pad(block, (0, n - len(block))).astype(np.float32), False


def watch(stt, clip):
    """The live watcher itself over a clip, its checks run in line: seconds into the clip when it stopped him, else None."""
    mic, hits = Mic(clip), []
    watcher = wordstop.WordStopWatcher(mic, stt.transcribe_plain, lambda _reason: hits.append(mic.at / 16000),
                                       enabled=True, long_talk=True, told=stt.transcribe_told)
    watcher.check_async = watcher.check
    mic.watcher = watcher
    watcher._run()
    return hits[0] if hits else None


def watcher_replay(people, video):
    from jarvis import stt as speech
    stt, failed = speech.Transcriber(), []
    quiet = np.zeros(16000, np.float32)
    say = lambda words, who, level: audio.set_rms(people.say(words, people.names[who]), level)
    you = say("Hey Jarvis, stop.", 0, 0.03)
    for level in (0.02, 0.014, 0.01):
        for shift in (0.0, 0.25, 0.5):
            clip = np.concatenate([realuse.under_video(np.concatenate([np.zeros(int(shift * 16000), np.float32), you]),
                                                       audio.set_rms(video, level)), quiet])
            at = watch(stt, clip)
            after = None if at is None else at - realuse.NOISY_LEAD - shift
            print(f"watcher, video {level}, your words {shift} s later: stopped {after if after is None else round(after, 2)} s after you began")
            if after is None or not 0 <= after <= 3.0:
                failed.append(f"watcher {level}/{shift}")
    noise = (np.random.default_rng(1).standard_normal(16000 * 8) * 0.01).astype(np.float32)
    travis = say("Hey Travis, stop by the shop tonight.", 0, 0.03)
    story = say("For forty years Thomas kept the light burning, and nobody could stop him. Jarvis never came up.", 0, 0.02)
    never = {"the video": video, "the other video": say(realuse.VIDEO_ALONE, 1, 0.03), "noise": noise, "silence": np.zeros(64000, np.float32),
             "stop by the shop": np.concatenate([quiet, travis, quiet]), "stop by the shop over the video": realuse.under_video(travis, video),
             "a story": story}
    for label, clip in never.items():
        at = watch(stt, np.concatenate([clip, quiet]))
        print(f"watcher, {label}: {'quiet' if at is None else f'STOPPED at {at:.2f} s'}")
        if at is not None:
            failed.append(f"watcher false stop: {label}")
    return failed


def main():
    from jarvis import stt as speech
    stt, people = speech.Transcriber(), audio.People("voices")
    you = audio.set_rms(people.say("Hey Jarvis, stop.", people.names[0]), 0.03)
    video = audio.set_rms(people.say(realuse.VIDEO_OVER, people.names[1]), 0.02)
    clip = np.concatenate([realuse.under_video(you, video), np.zeros(16000, np.float32)])
    print(f"your words 1.5 to {1.5 + len(you) / 16000:.2f} s")
    for end in np.arange(2.4, 4.8, 0.2):
        for seconds in (1.3, 1.5, 1.9, 2.4):
            window = clip[int(max(0, end - seconds) * 16000):int(end * 16000)]
            for told in ("Hey Jarvis, stop.", "Jarvis, stop."):
                heard = stt._hear(window, told, quiet=True)
                print(f"watcher end {end:.1f} len {seconds} {told!r}: ok={heard.ok} {heard.text!r} -> {bool(wordstop.decide_mixed(heard.text, '', need_stop=True))}")
    return 0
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
        print(f"{label}: wake model or plain Whisper alone would stop: {stopped}")
    failed += watcher_replay(people, video)
    print("FAILED: " + ", ".join(failed) if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
