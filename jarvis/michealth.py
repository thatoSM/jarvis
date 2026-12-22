"""Watches the microphone and says ONCE, with the fix, when it is the wrong one, muted, too quiet or clipping."""
import threading

import numpy as np

from . import config

SETTINGS = "Windows Settings, System, Sound, Input"
MESSAGES = {
    "wrong_device": "The microphone you picked is not connected, so I am using the Windows default. Plug it in, or run run.ps1 -Mode mic.",
    "muted": f"Your microphone is sending pure silence. Check its mute switch, then {SETTINGS}.",
    "clipping": f"Your microphone is too loud and distorting. Lower the input volume in {SETTINGS}.",
    "quiet": f"I can barely hear you, even at full gain. Raise the input volume in {SETTINGS}, or move the microphone closer.",
}
RATE = 16000


class MicHealth:
    def __init__(self, say, window_seconds=30.0):
        self.say, self.window = say, int(window_seconds * RATE)
        self.told = set()
        self.quiet_requests = 0
        self._reset()

    def _reset(self):
        self.samples, self.peak, self.clipped = 0, 0.0, 0

    def tell(self, problem):
        if problem in self.told:
            return
        self.told.add(problem)
        print(f"(Microphone: {MESSAGES[problem]})")
        self.say(MESSAGES[problem])

    def feed(self, frame):
        """Every frame from the mic, all the time."""
        x = np.abs(np.asarray(frame, dtype=np.float32))
        self.samples += len(x)
        self.peak = max(self.peak, float(x.max()) if len(x) else 0.0)
        self.clipped += int((x >= 0.99).sum())
        if self.samples < self.window:
            return
        if self.peak == 0.0:  # exactly zero: even a very quiet room is not this quiet unless the mic is muted
            self.tell("muted")
        elif self.clipped > 0.01 * self.samples:
            self.tell("clipping")
        self._reset()

    def request(self, level, gain):
        """After a recorded request: its loudest moment (0-1) and the automatic gain that was in use."""
        quiet = level < 2 * config.FOLLOWUP_MIN_LEVEL and gain >= 15.9
        self.quiet_requests = self.quiet_requests + 1 if quiet else 0
        if self.quiet_requests >= 2:
            self.tell("quiet")

    def watch(self, mic, stop=None):
        stop = stop or threading.Event()

        def run():
            try:
                with mic.listen("float32") as stream:
                    while not stop.is_set():
                        self.feed(stream.read(512)[0])
            except Exception as err:
                print(f"(microphone check ended: {err})")
        threading.Thread(target=run, daemon=True, name="mic-health").start()
        return stop
