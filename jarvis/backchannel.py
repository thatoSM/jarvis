"""Optional backchannels: while you speak for a long time, Jarvis occasionally says a quiet "mm-hm"
at a natural pause so you know he is listening. Off by default (--backchannel, with --wake).
Never during a yes/no question, and never more often than the cooldown."""
from . import config, confirm

PAUSE_SECONDS = 0.4  # a gap this long inside your speech is a natural place for "mm-hm"


class Backchannel:
    def __init__(self, speaker, min_speech=None, cooldown=None, phrases=None):
        self.speaker = speaker
        self.min_speech = config.BACKCHANNEL_MIN_SECONDS if min_speech is None else min_speech
        self.cooldown = config.BACKCHANNEL_COOLDOWN if cooldown is None else cooldown
        self.phrases = list(config.BACKCHANNEL_PHRASES if phrases is None else phrases)
        self.count = 0  # how many were said in the current request, for the latency log
        self._last_at = None  # time (in seconds since the recording started) of the last one

    def new_request(self):
        self.count, self._last_at = 0, None

    def prepare(self):
        """Synthesize the phrases once now, so the first "mm-hm" is not late."""
        for phrase in self.phrases:
            self.speaker.prepare_backchannel(phrase)

    def should_fire(self, elapsed, speech_seconds, quiet) -> bool:
        """elapsed: seconds since recording began. speech_seconds: how much of it was you talking.
        quiet: length of the pause happening right now. Fires once, when a pause first reaches PAUSE_SECONDS."""
        if confirm.is_asking() or not self.phrases:
            return False
        if speech_seconds < self.min_speech or quiet < PAUSE_SECONDS:
            return False
        if self._last_at is not None and elapsed - self._last_at < self.cooldown:
            return False
        return True

    def fire(self, elapsed) -> float:
        """Say it quietly. Returns how many seconds the sound lasts (the recorder ignores them)."""
        phrase = self.phrases[self.count % len(self.phrases)]
        self._last_at = elapsed
        self.count += 1
        return self.speaker.backchannel(phrase)
