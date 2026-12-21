"""--brain live: the task is SPOKEN (Piper) into a real Gemini Live session, so the whole online path is measured.
Needs a Piper voice, GEMINI_API_KEY and internet. Not run in CI (no key there)."""
from .. import checkall, config, live


class LiveBrain:
    def ask(self, prompt, on_sentence=None):
        audio = checkall.synth(prompt)
        if audio is None:
            raise RuntimeError("no Piper voice installed to speak the task (run setup.ps1)")
        sess = live.LiveSession()
        sess._player_factory = lambda: checkall._CapturePlayer()
        sess._source_factory = lambda mic, muted: checkall._FeedSource([(0.5, audio)])
        old = config.FOLLOWUP_SECONDS
        config.FOLLOWUP_SECONDS = 2  # no follow-up wait: one task, one conversation
        try:
            sess.converse(None, say=lambda *a: on_sentence and a and on_sentence(" ".join(str(x) for x in a)))
        finally:
            config.FOLLOWUP_SECONDS = old
