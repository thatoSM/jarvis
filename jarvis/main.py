import sys

from .brain import Brain


def reply(brain, text, speaker=None):
    try:
        answer = brain.ask(text)
        print(f"Jarvis: {answer}")
        if speaker:
            speaker.speak(answer)
            speaker.wait()  # finish talking before we listen again, or the mic hears Jarvis
    except Exception as err:  # e.g. quota or network; keep the loop alive
        print(f"Jarvis: Sorry, something went wrong ({err})")


def text_loop(brain, speaker):
    print("Jarvis online. Type 'quit' to exit.")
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
    while True:
        try:
            audio = record_while_held()
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            continue
        text = stt.transcribe(audio)
        if not text:
            print("(heard nothing)")
            continue
        print(f"You: {text}")
        reply(brain, text, speaker)


def wake_loop(brain, speaker):
    from .wake import WakeListener
    from .stt import Transcriber

    print("Loading wake word + Whisper (first run downloads models)...")
    listener = WakeListener()
    stt = Transcriber()
    print(f"Whisper ready on {stt.device}. Say 'hey jarvis'. Ctrl+C to quit.")
    while True:
        try:
            listener.wait_for_wake_word()
            print("(listening...)")
            audio = listener.record_request()
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            print("(heard nothing)")
            continue
        text = stt.transcribe(audio)
        if not text:
            print("(heard nothing)")
            continue
        print(f"You: {text}")
        reply(brain, text, speaker)  # blocks until speech ends; mic is closed meanwhile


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
    brain = Brain(fresh="--new" in sys.argv)  # --new forgets chat history (facts and notes stay)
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
