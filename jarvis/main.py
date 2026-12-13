import sys

from . import confirm, latency
from .brain import Brain

SAMPLE_RATE = 16000
KNOWN_FLAGS = {"--voice", "--wake", "--mute", "--new", "--latency", "--offline"}


def reply(brain, text, speaker=None, turn=None):
    turn = turn or latency.Turn()
    spoken = []  # sentences a streaming brain already handed to the speaker

    def say(sentence):
        spoken.append(sentence)
        speaker.speak_part(sentence)

    try:
        with turn.step("llm"):
            answer = brain.ask(text, on_sentence=say if speaker else None)
        # Time spent waiting for your yes/no isn't the model's fault, so move it to its own step
        waited = confirm.take_wait_time()
        if waited:
            turn.set("confirm", waited)
            turn.set("llm", turn.steps["llm"] - waited)
        timings = getattr(brain, "timings", None)
        for key, value in (timings if isinstance(timings, dict) else {}).items():
            turn.set("llm_" + key, value - waited)
        turn.backend = getattr(brain, "active", None)
        print(f"Jarvis: {answer}")
        if speaker:
            if not spoken:  # nothing streamed (e.g. a tool-only answer): speak the whole answer now
                speaker.speak(answer)
            speaker.wait()  # finish talking before we listen again, or the mic hears Jarvis
            turn.set("first_speech", speaker.first_speech_seconds())
        turn.save(text)
    except Exception as err:  # e.g. quota or network; keep the loop alive
        print(f"Jarvis: Sorry, something went wrong ({err})")


def text_confirmer(question):
    return confirm.is_yes(input(f"Jarvis: {question} (yes/no) "))


def voice_confirmer(listen, stt, speaker):
    """Ask out loud, then listen for the answer with the same method as normal requests."""
    def ask(question):
        prompt = f"{question} Say yes or no."
        print(f"Jarvis: {prompt}")
        if speaker:
            speaker.speak(prompt)
            speaker.wait()
        audio = listen()
        text = stt.transcribe(audio) if len(audio) else ""
        print(f"You: {text or '(heard nothing)'}")
        return confirm.is_yes(text)  # silence counts as no
    return ask


def text_loop(brain, speaker):
    print("Jarvis online. Type 'quit' to exit.")
    confirm.set_confirmer(text_confirmer)
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.lower() in {"quit", "exit"}:
            break
        reply(brain, text, speaker)


def voice_loop(brain, speaker):
    # Imported here so text mode works even without the audio packages installed.
    from .audio import record_while_held
    from .stt import Transcriber

    print("Loading Whisper (first run downloads ~500MB)...")
    stt = Transcriber()
    print(f"Whisper ready on {stt.device}. Hold F9 to talk, release to send. Ctrl+C to quit.")
    # For yes/no questions you also answer by holding F9
    confirm.set_confirmer(voice_confirmer(record_while_held, stt, speaker))
    while True:
        try:
            audio = record_while_held()
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            continue
        turn = latency.Turn()
        turn.set("record", len(audio) / SAMPLE_RATE)  # length of your speech; the wait for the key isn't "latency"
        with turn.step("transcribe"):
            text = stt.transcribe(audio)
        if not text:
            print("(heard nothing)")
            continue
        print(f"You: {text}")
        reply(brain, text, speaker, turn)


def wake_loop(brain, speaker):
    from .wake import WakeListener
    from .stt import Transcriber

    print("Loading wake word + Whisper (first run downloads models)...")
    listener = WakeListener()
    stt = Transcriber()
    print(f"Whisper ready on {stt.device}. Say 'hey jarvis'. Ctrl+C to quit.")
    # For yes/no questions there is no wake word: just answer after Jarvis finishes asking
    confirm.set_confirmer(voice_confirmer(listener.record_request, stt, speaker))
    while True:
        try:
            listener.wait_for_wake_word()
            print("(listening...)")
            turn = latency.Turn()
            with turn.step("record"):  # includes the short pause that ends your sentence
                audio = listener.record_request()
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            print("(heard nothing)")
            continue
        with turn.step("transcribe"):
            text = stt.transcribe(audio)
        if not text:
            print("(heard nothing)")
            continue
        print(f"You: {text}")
        reply(brain, text, speaker, turn)  # blocks until speech ends; mic is closed meanwhile


def load_speaker():
    if "--mute" in sys.argv:
        return None
    try:
        from .tts import Speaker  # imported here so --mute works without the audio packages
        return Speaker()
    except Exception as err:  # missing voice file etc. should not stop Jarvis
        print(f"Voice disabled: {err}")
        return None


def main():
    unknown = [a for a in sys.argv[1:] if a not in KNOWN_FLAGS]
    if unknown:  # a typo like --voce would otherwise silently start text mode
        sys.exit(f"Unknown option: {' '.join(unknown)}\nValid options: {' '.join(sorted(KNOWN_FLAGS))}")
    if "--latency" in sys.argv:  # no Gemini key needed just to read the log
        print(latency.summary())
        return
    # --offline: local Ollama model first, Gemini only if Ollama isn't running
    brain = Brain(fresh="--new" in sys.argv, prefer="ollama" if "--offline" in sys.argv else None)  # --new forgets chat history (facts and notes stay)
    print("Brain: " + " then ".join(b.name for b in brain.backends) + " (the first one that works answers)")
    speaker = load_speaker()
    if "--wake" in sys.argv:
        wake_loop(brain, speaker)
    elif "--voice" in sys.argv:
        voice_loop(brain, speaker)
    else:
        text_loop(brain, speaker)
    print("Goodbye.")


if __name__ == "__main__":
    main()
