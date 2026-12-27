"""Automatic gain for the wake-word model. Your mic is quiet (speech is about 0.005-0.009 on a 0-1 scale) and
openWakeWord scores quiet speech lower, which is one reason "hey jarvis" needed two tries. We lift quiet audio
towards a healthy level before the model sees it. Loud audio is never touched (gain never drops below 1)."""
import numpy as np


MIN_VOICE = 300  # a block quieter than this never sets the level: hiss, not you
OVER_NOISE = 3.0  # without a voice detector, a block this many times louder than the room counts as a voice


class AutoGain:
    """WHY the level is HELD between your words: the old one halved it every 3 s of silence, so after any pause the boost was
    back at 16x (26 and 27 Dec logs) and your next "hey jarvis" started far too loud. Now only speech moves it. Before he has
    heard you the boost is `rest_gain`, and a level set by something loud drifts back there over a few minutes."""

    def __init__(self, target_peak=12000, max_gain=16.0, floor_peak=600, hold_seconds=3.0, block_seconds=0.08,
                 rest_gain=8.0, rest_seconds=60.0):
        self.target_peak, self.max_gain, self.floor_peak = target_peak, max_gain, floor_peak
        self.decay = 0.5 ** (block_seconds / hold_seconds)  # while you talk, quieter speech takes over in a few seconds
        self.drift = 0.5 ** (block_seconds / rest_seconds)  # in silence the level barely moves
        self.rest_level = target_peak / min(rest_gain, max_gain)
        self.reset()

    def reset(self):
        self.level, self.noise = 0.0, None  # level 0 = not heard you yet
        self.gain = float(np.clip(self.target_peak / self.rest_level, 1.0, self.max_gain))

    def apply(self, block, learn=None):
        """int16 block in, int16 block out (clipped, never wraps around).
        `learn`: True = this is your voice, False = it is not (a beep, his own voice), None = judge it against the room noise.
        The wake listener passes the voice detector's verdict."""
        peak = float(np.max(np.abs(block.astype(np.int32)))) if len(block) else 0.0
        self.noise = peak if self.noise is None or peak < self.noise else max(self.noise * 1.01, 1.0)
        if learn is None:
            learn = peak >= OVER_NOISE * self.noise
        if learn and peak >= MIN_VOICE:
            self.level = max(peak, self.level * self.decay)
        elif self.level:
            self.level = self.rest_level + (self.level - self.rest_level) * self.drift
        self.gain = float(np.clip(self.target_peak / max(self.level or self.rest_level, self.floor_peak), 1.0, self.max_gain))
        lift = min(self.gain, max(1.0, self.target_peak / max(peak, 1.0)))  # a loud block is turned down for itself only
        if lift == 1.0:
            return block
        return np.clip(block.astype(np.float32) * lift, -32768, 32767).astype(np.int16)
