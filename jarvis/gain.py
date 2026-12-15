"""Automatic gain for the wake-word model. Your mic is quiet (speech is about 0.005-0.009 on a 0-1 scale) and
openWakeWord scores quiet speech lower, which is one reason "hey jarvis" needed two tries. We lift quiet audio
towards a healthy level before the model sees it. Loud audio is never touched (gain never drops below 1)."""
import numpy as np


class AutoGain:
    def __init__(self, target_peak=12000, max_gain=16.0, floor_peak=600, hold_seconds=3.0, block_seconds=0.08):
        self.target_peak, self.max_gain, self.floor_peak = target_peak, max_gain, floor_peak
        self.decay = 0.5 ** (block_seconds / hold_seconds)  # the loudness memory halves every hold_seconds
        self.level = 0.0
        self.gain = 1.0

    def reset(self):
        self.level, self.gain = 0.0, 1.0

    def apply(self, block, learn=True):
        """int16 block in, int16 block out (clipped, never wraps around).
        `learn=False`: use the gain but don't learn from this block. The wake listener passes the voice detector's verdict,
        so only YOUR voice sets the level. WHY: the "talk now" beep is loud at the mic; learning from it dropped the gain
        to 1.2 for seconds (real selftest log), and the "hey jarvis" right after it was barely boosted."""
        peak = float(np.max(np.abs(block.astype(np.int32)))) if len(block) else 0.0
        # WHY floor_peak: in a silent room the "level" is tiny; without a floor the gain would hit max and boost hiss
        self.level = max(peak if learn else 0.0, self.level * self.decay)
        self.gain = float(np.clip(self.target_peak / max(self.level, self.floor_peak), 1.0, self.max_gain))
        if self.gain == 1.0:
            return block
        return np.clip(block.astype(np.float32) * self.gain, -32768, 32767).astype(np.int16)
