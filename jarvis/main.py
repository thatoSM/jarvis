import socket
import sys
import time

from . import config, confirm, followup, latency
from .brain import Brain
from .streaming import Interrupted

SAMPLE_RATE = 16000
KNOWN_FLAGS = {"--voice", "--wake", "--mute", "--new", "--latency", "--offline", "--barge-in", "--no-barge-in", "--backchannel", "--avatar"}


def reply(brain, text, speaker=None, turn=None, barge=None, wake_at=None):
    turn = turn or latency.Turn()
    cues = getattr(speaker, "cues", None)
    turn.tts = getattr(speaker, "engine", None)
    spoken = []  # sentences a streaming brain already handed to the speaker

    def say(sentence):
        if barge and barge.interrupted:
            raise Interrupted()  # stops the model writing a reply nobody is listening to
        spoken.append(sentence)
        speaker.speak_part(sentence)

    if barge and speaker:
        barge.start(speaker)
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
            # WHY the barge check: you may have talked over him while a tool ran, before any sentence streamed.
            # Speaking the whole answer now would play the old reply over your new request.
            if not spoken and not (barge and barge.interrupted):  # nothing streamed (e.g. a tool-only answer): speak it all now
                speaker.speak(answer)
            speaker.wait()  # finish talking before we listen again, or the mic hears Jarvis
            turn.set("first_speech", speaker.first_speech_seconds())
    except Interrupted:
        pass  # handled below
    except Exception as err:  # e.g. quota or network; keep the loop alive
        print(f"Jarvis: Sorry, something went wrong ({err})")
        return None
    finally:
        if cues:
            cues.stop_thinking()  # covers an error or a tool-only answer where no word ever played
        if barge:
            barge.stop()
    first_audio = speaker.first_audio_time() if speaker and hasattr(speaker, "first_audio_time") else None
    if wake_at is not None and first_audio is not None:
        turn.set("wake_to_first_audio", first_audio - wake_at)  # "hey jarvis" heard -> first sound of the reply
    if barge and barge.interrupted:
        print("(interrupted)")
        brain.mark_interrupted(text, speaker.played_text())
        turn.set("barge_in_stop", barge.stop_seconds)
    turn.save(text)
    if barge and barge.interrupted:
        return None
    return answer  # the wake loop uses it to spot his own echo in a follow-up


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


def wake_loop(brain, speaker, barge=None, backchannel=None):
    from .wake import WakeListener
    from .stt import Transcriber

    print("Loading wake word + Whisper (first run downloads models)...")
    listener = WakeListener()
    stt = Transcriber()
    print(f"Whisper ready on {stt.device}. Say 'hey jarvis'. Ctrl+C to quit.")
    if barge:
        print("Barge-in on: talk over Jarvis to stop him (headphones work best).")
    if backchannel:
        backchannel.prepare()
        print("Backchannels on: a quiet 'mm-hm' if you talk for a long time.")
    # For yes/no questions there is no wake word: just answer after Jarvis finishes asking
    # (and no backchannel there: only the main request below gets one)
    confirm.set_confirmer(voice_confirmer(listener.record_request, stt, speaker))
    cues = getattr(speaker, "cues", None)
    follow_up = None  # audio of the words that interrupted Jarvis: no wake word needed for those
    window = False  # True right after a reply: listen for FOLLOWUP_SECONDS without the wake word
    last_answer = ""
    while True:
        wake_at = None
        in_window = window and follow_up is None
        window = False
        try:
            if follow_up is None and not in_window:
                state("waiting for the wake word")
                listener.wait_for_wake_word()
                wake_at = time.perf_counter()
                if cues:
                    cues.chime()  # blocks until the ding is over: the mic opens only after it
                print("(listening...)")
            elif in_window:
                time.sleep(config.FOLLOWUP_SETTLE)  # he has stopped; let the room echo die before the mic opens
                state(f"follow-up window open for {config.FOLLOWUP_SECONDS:g}s: no wake word needed")
            turn = latency.Turn()
            if backchannel:
                backchannel.new_request()
            with turn.step("record"):  # includes the short pause that ends your sentence
                if in_window:
                    audio = listener.record_request((), backchannel, no_speech_timeout=config.FOLLOWUP_SECONDS)
                else:
                    audio = listener.record_request(follow_up or (), backchannel)
            follow_up = None
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            if in_window:
                state("follow-up window closed: silence")
            else:
                print("(heard nothing)")
            continue
        if cues:
            cues.start_thinking()  # the mic is closed now; the hum stops at the first word (or on any error)
        try:
            with turn.step("transcribe"):
                text = stt.transcribe(audio)
        except Exception:
            if cues:
                cues.stop_thinking()
            raise
        ignore = None
        if not text:
            ignore = "heard nothing"
        elif in_window and followup.is_end_phrase(text):
            ignore = f"end phrase ({text!r})"
        elif in_window and followup.looks_like_echo(text, last_answer):
            ignore = f"that was his own echo ({text!r})"
        if ignore:
            if cues:
                cues.stop_thinking()
            if in_window:
                state(f"follow-up window closed: {ignore}")
            else:
                print("(heard nothing)")
            continue
        print(f"You: {text}")
        if backchannel:
            turn.set("backchannels", backchannel.count)
        answer = reply(brain, text, speaker, turn, barge, wake_at)  # blocks until speech ends (or you interrupt)
        if barge and barge.interrupted:
            follow_up = barge.captured
        elif answer and config.FOLLOWUP_SECONDS > 0:
            last_answer, window = answer, True  # the mic stays closed until reply() returns, so he never hears himself


_instance_lock = None


def state(message):
    print(f"[state] {message}")  # visible on purpose: shows when the mic is open without a wake word


def single_instance():
    """Two Jarvis programs running at once = two voices answering. Holding a local port is the lock:
    the system frees it when the program exits, even after a crash, so it can never be left stale."""
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 47653))
    except OSError:
        sys.exit("Jarvis is already running (another PowerShell window, or a leftover python.exe in Task Manager). "
                 "Close it first, or two voices will answer at once.")
    return lock  # keep the reference alive


def barge_wanted(argv):
    """--barge-in turns it on; otherwise config.BARGE_IN_DEFAULT decides. --no-barge-in always turns it off."""
    if "--no-barge-in" in argv:
        return False
    return "--barge-in" in argv or config.BARGE_IN_DEFAULT


def load_speaker():
    if "--mute" in sys.argv:
        return None
    try:
        from .tts import Speaker  # imported here so --mute works without the audio packages
        speaker = Speaker()
        print(f"Voice: {speaker.engine}" + (f" ({config.KOKORO_VOICE})" if speaker.engine == "kokoro" else ""))
        if "--wake" in sys.argv and (config.WAKE_CHIME or config.THINKING_SOUND):
            from .sounds import Cues
            speaker.cues = Cues()
        return speaker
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
    for flag in ("--barge-in", "--backchannel"):
        if flag in sys.argv and "--wake" not in sys.argv:
            sys.exit(f"{flag} only works together with --wake (the mic is open all the time there).")
    if "--barge-in" in sys.argv and "--no-barge-in" in sys.argv:
        sys.exit("Pick one: --barge-in or --no-barge-in.")
    if "--wake" in sys.argv:
        global _instance_lock
        _instance_lock = single_instance()  # before the slow model loading
    # --offline: local Ollama model first, Gemini only if Ollama isn't running
    brain = Brain(fresh="--new" in sys.argv, prefer="ollama" if "--offline" in sys.argv else None)  # --new forgets chat history (facts and notes stay)
    print("Brain: " + " then ".join(b.name for b in brain.backends) + " (the first one that works answers)")
    speaker = load_speaker()
    if "--avatar" in sys.argv:  # optional face window; returns None (and says why) instead of ever failing
        from . import avatar
        avatar.start(speaker)
    if "--wake" in sys.argv:
        barge = None
        if barge_wanted(sys.argv):
            if speaker is None:
                print("Barge-in needs Jarvis to speak: it is off because of --mute or a missing voice.")
            else:
                from .bargein import MicBarge
                barge = MicBarge()
        backchannel = None
        if "--backchannel" in sys.argv:
            if speaker is None:
                print("Backchannels need Jarvis to speak: they are off because of --mute or a missing voice.")
            else:
                from .backchannel import Backchannel
                backchannel = Backchannel(speaker)
        wake_loop(brain, speaker, barge, backchannel)
    elif "--voice" in sys.argv:
        voice_loop(brain, speaker)
    else:
        text_loop(brain, speaker)
    print("Goodbye.")


if __name__ == "__main__":
    main()
