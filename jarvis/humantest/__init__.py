"""Human-like testing for Jarvis (`.\run.ps1 -Mode humantest` and `-Mode roomtest`).

humantest: a made-up "person" talks to the REAL pipeline (wake word -> voice detector -> Whisper -> the loop -> reply ->
Piper) through a fake microphone that plays audio files, with TV, music and kitchen noise mixed in. Nothing needs a
microphone or speakers, so it can run on a CI machine as well as on your PC.
roomtest: the same clips, but played through your REAL speakers while Jarvis listens on the REAL microphone.

Nothing here is imported by Jarvis itself: deleting this folder (and data/humantest) removes the feature."""
