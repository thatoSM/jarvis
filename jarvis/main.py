import sys

from .brain import Brain


def reply(brain, text):
    try:
        print(f"Jarvis: {brain.ask(text)}")
    except Exception as err:  # e.g. quota or network; keep the loop alive
        print(f"Jarvis: Sorry, something went wrong ({err})")


def text_loop(brain):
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
        reply(brain, text)


def voice_loop(brain):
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
        reply(brain, text)


def main():
    brain = Brain()
    if "--voice" in sys.argv:
        voice_loop(brain)
    else:
        text_loop(brain)
    print("Goodbye.")


if __name__ == "__main__":
    main()
