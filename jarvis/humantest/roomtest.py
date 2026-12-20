"""roomtest: the same made-up people, but played through YOUR speakers while Jarvis listens on YOUR microphone.
Everything else (wake word, Whisper, Piper, barge-in) is real too, so this is the only test that includes your room's
echo, your speaker volume and your mic. Needs the PC. Turn the speaker volume to your normal level first."""
import threading
import time
from pathlib import Path

import numpy as np

from . import audio


class RealRoom:
    """Same surface as room.Room, but the audio goes out of the speakers. Time is the wall clock."""

    def __init__(self, speaker):
        import sounddevice as sd
        self.sd, self.speaker = sd, speaker
        self.t0 = time.monotonic()
        self.lock = threading.Lock()
        self.clips, self.bed, self.bed_pos = [], None, 0
        self.user_log, self.jarvis_log = [], []
        self.echo_gain, self.speed = 1.0, 1.0
        self.stream = sd.OutputStream(samplerate=audio.RATE, channels=1, dtype="float32", callback=self._callback, blocksize=1024)
        self.stream.start()

    @property
    def now(self):
        return time.monotonic() - self.t0

    def set_speed(self, speed):
        pass

    def sleep(self, seconds):
        time.sleep(seconds)

    def wait_until(self, t, timeout=None):
        time.sleep(max(0.0, t - self.now))

    def set_bed(self, bed):
        with self.lock:
            self.bed, self.bed_pos = bed, 0

    def _callback(self, outdata, frames, _time, _status):
        with self.lock:
            out = self.bed.get(self.bed_pos, frames).copy() if self.bed is not None else np.zeros(frames, np.float32)
            self.bed_pos += frames
            for clip in self.clips:
                chunk = clip[1][clip[0]:clip[0] + frames]
                out[:len(chunk)] += chunk
                clip[0] += frames
            self.clips = [c for c in self.clips if c[0] < len(c[1])]
        outdata[:, 0] = np.clip(out, -1.0, 1.0)

    def play_user(self, samples, label=""):
        start = self.now
        with self.lock:
            self.clips.append([0, np.asarray(samples, dtype=np.float32)])
        end = start + len(samples) / audio.RATE
        self.user_log.append((label, start, end))
        return end

    def note_jarvis(self):
        self.jarvis_log.append((self.now, self.now))

    def jarvis_active(self):
        return bool(self.speaker.is_speaking())

    def jarvis_playing_at(self, seconds, slack=0.0):
        return False

    def user_active_at(self, seconds, slack=0.0):
        return any(a - slack <= seconds <= b + slack for _, a, b in self.user_log)

    def close(self):
        self.stream.stop()
        self.stream.close()


ROOMTEST_NAMES = ("wake/silence/v0/s1.0p1.0", "wake/tv/v1/s1.0p1.0", "wake/kitchen/v2/s0.85p0.92", "nearmiss/0", "nearmiss/2",
                  "chat/time", "action/yes", "action/no", "action/mumbled-answer", "interrupt/stop", "no-self-interrupt/silence",
                  "multi-turn/3turns/silence", "multi-turn/2turns/kitchen", "unclear/mumble", "bait/music-after-wake",
                  "no-self-interrupt/music", "multi-turn/3turns/tv", "wake/music/v3/s1.25p1.1", "chat/kitchen", "silence/after-wake")


def roomtest(args):
    from jarvis import confirm, main, tts
    from jarvis.mic import SharedMic
    from jarvis.tools import apps
    from jarvis.voiceloop import VoiceLoop
    from . import report
    from .rig import Rig, make_bed_factory
    from .scenarios import default_set
    from .__main__ import build_parts, seed_notes

    out = Path(args.out)
    people = audio.People(out / "voices", audio.PEOPLE_VOICES[:args.voices])
    parts = build_parts(args, args.brain)
    from jarvis import speakerid
    speakerid.install(None)  # the test "people" are Piper voices, not you: with your real voiceprint loaded they would all be dropped
    room = RealRoom(parts["speaker"])
    rig = Rig(room, people, parts)
    rig.build(VoiceLoop, main.reply, confirm.set_confirmer, main.voice_confirmer, SharedMic, tts, confirm, apps, real_audio=True,
              share_mic=main.share_mic)
    seed_notes()
    rig.start()
    beds = make_bed_factory(people)
    by_name = {s.name: s for s in default_set(False)}
    plan = [by_name[n] for n in ROOMTEST_NAMES if n in by_name]
    print("roomtest: keep the room quiet and the speakers at your normal volume. Jarvis will talk. About "
          f"{args.minutes:g} minutes.", flush=True)
    rng, results, records, started = np.random.default_rng(3), [], [], time.time()
    time.sleep(2)
    for i, sc in enumerate(plan, 1):
        if time.time() - started > args.minutes * 60:
            print("Time is up: the rest is skipped.", flush=True)
            break
        rec = rig.run(sc, beds, rng)
        res = report.evaluate(rec)
        results.append(res)
        records.append(rec)
        print(f"[{i}/{len(plan)}] {'ok  ' if res.ok else 'FAIL'} {sc.name}{'' if res.ok else ' - ' + '; '.join(res.problems)}", flush=True)
        time.sleep(1.5)
    room.close()
    m = report.summarize(results, None)
    setup = ["Played through your real speakers; Jarvis listened on your real microphone, with your real wake word, Whisper and Piper.",
             "Brain: " + ("real" if args.brain == "real" else "pretend model (no key needed)") + ".",
             "Far fewer trials than `humantest`: treat the wake rate as a spot check, the self-interruption and echo lines as the real result.",
             f"Total time {(time.time() - started) / 60:.0f} min."]
    text = report.markdown(results, m, setup)
    path = out / "roomtest-report.md"
    path.write_text(text, encoding="utf-8")
    print("\n" + text + f"\nReport saved to {path}")
    return 0 if all(r.ok for r in results if not r.info) else 1
