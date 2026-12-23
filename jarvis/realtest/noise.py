"""20 long answers with a "TV" talking behind them:  .\\run.ps1 -Mode realtest -Noise
Another voice starts 1.2 s after each question. Every answer must still reach its end. ("stop" cannot be tested this way:
it is heard by your real microphone. TESTING.md has the 10 tries to do by hand.)"""
from .cases import Case, says

TV = ("Tonight on the evening news, the weather will be warm across the province.",
      "Stay with us, after the break we talk to a farmer about the price of maize.",
      "Hey, did you see the match yesterday? I could not believe that last goal.")
_TOPICS = ("the moon", "the ocean", "how a car engine works", "why the sky is blue", "the history of Johannesburg", "how bread is made",
           "what a volcano is", "how the heart works", "the rules of chess", "how rain forms", "what the internet is", "lions",
           "how a phone battery works", "the planet Mars", "how to stay healthy", "what electricity is", "how airplanes fly",
           "the Great Pyramid", "why we sleep", "how a bicycle stays up")
NOISE_CASES = [Case(f"long_{n}", f"Tell me about {topic} in five sentences.", says(r"[.!?][\"')\]]*\s*$")) for n, topic in enumerate(_TOPICS, 1)]
assert len(NOISE_CASES) == 20
