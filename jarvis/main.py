import functools
import os
import re
import json
import sys
import threading
import time

import numpy as np

from . import camera, cancel, checkpoint, config, confirm, correction, health, hearing, hud, identity, interruptlog, latency, localcmd, mistakes, quiet, request, runtime, speakerid, stages, status, stopflag, trace
from . import hudpanels
from .brain import Brain
from .streaming import Interrupted
from .voiceloop import VoiceLoop

SAMPLE_RATE = 16000
KNOWN_FLAGS = {"--voice", "--wake", "--mute", "--new", "--latency", "--offline", "--barge-in", "--no-barge-in", "--backchannel", "--avatar", "--selftest", "--dashboard", "--captions", "--no-captions", "--no-live"}


GAVE_UP = f"That took longer than {config.TOOL_GIVE_UP:g} seconds, so I stopped waiting; it may not be finished. Please check and ask again."


def _still_working(speaker):
    """The quiet two-note "still working" sound Live uses (no second voice)."""
    print("(still working...)")
    if speaker is None:
        return
    try:
        import numpy as np
        import sounddevice as sd
        from .live import soft_tick
        sd.play(quiet.silence(np.frombuffer(soft_tick(), dtype=np.int16)), 24000)
    except Exception:
        pass


def _answer(brain, text, on_sentence):
    """A screen question is read and spoken sentence by sentence; everything else goes to the model."""
    from . import screenread
    return screenread.answer(brain, text, on_sentence)


def reply(brain, text, speaker=None, turn=None, barge=None, wake_at=None):
    with stopflag.busy():  # Esc twice / "hey jarvis" only count while a request is being worked on
        answer = _reply(brain, text, speaker, turn, barge, wake_at)
        corrected = confirm.take_correction()
        if corrected and not stopflag.is_stopped():
            answer = _reply(brain, corrected, speaker, None, barge, None)
        return answer


def _reply(brain, text, speaker=None, turn=None, barge=None, wake_at=None):
    turn = turn or latency.Turn()
    hearing.note(text)  # "no, I said X" teaches what the sentence before it meant
    interruptlog.next_turn()
    cues = getattr(speaker, "cues", None)
    turn.tts = getattr(speaker, "engine", None)
    spoken = []  # sentences a streaming brain already handed to the speaker

    def say(sentence):
        if (barge and barge.interrupted) or stopflag.cancelled():
            raise Interrupted()  # stops the model writing a reply nobody is listening to
        sentence = checkpoint.clean(None, sentence)  # positions and tool names, also on paths that skip the brain
        if not sentence:
            return
        spoken.append(sentence)
        speaker.speak_part(sentence)

    if barge and speaker:
        barge.start(speaker)
    try:
        with turn.step("llm"):
            # WHY a thread: the model call cannot be interrupted, but WAITING for it can. A stop (Esc twice, "hey jarvis")
            # ends the wait at once, even while the model is still thinking and nothing has been said yet.
            local = localcmd.try_local(text)  # time, timer, volume, scroll, stop, open: no model, no internet, well under 1 s
            if getattr(local, "silent", False):
                return None  # half a sentence ("my move is"): wait for the rest
            answer = checkpoint.local(local) if local is not None else cancel.run(
                lambda: _answer(brain, text, say if speaker else None), extra=lambda: bool(barge and barge.interrupted),
                slow=(config.TOOL_STILL_WORKING, lambda: _still_working(speaker)),
                # like Live: each tool gets its own time (a finished one starts the clock again), a browser job its own limit
                give_up=lambda: max(config.TOOL_GIVE_UP, confirm.current().long),
                paused=confirm.is_asking, progress=lambda: (len(spoken), len(confirm.current().results)))
        # Time spent waiting for your yes/no isn't the model's fault, so move it to its own step
        waited = confirm.take_wait_time()
        if waited:
            turn.set("confirm", waited)
            turn.set("llm", turn.steps["llm"] - waited)
        timings = getattr(brain, "timings", None)
        for key, value in (timings if isinstance(timings, dict) else {}).items():
            turn.set("llm_" + key, value - waited)
        turn.backend = getattr(brain, "active", None)
        if not (answer or "").strip():
            answer = checkpoint.NO_ANSWER  # every request ends in something said
        trace.write(confirm.current() if local is None else None, text, answer, "local command" if local is not None else "text")
        print(f"Jarvis: {answer}")
        mistakes.note(text, answer)
        if speaker:
            # WHY the barge check: you may have talked over him while a tool ran, before any sentence streamed.
            # Speaking the whole answer now would play the old reply over your new request.
            if not spoken and not (barge and barge.interrupted):  # nothing streamed (e.g. a tool-only answer): speak it all now
                speaker.speak(answer)
            speaker.wait()  # finish talking before we listen again, or the mic hears Jarvis
            announce_mode(brain, speaker)  # "I'm offline..." only right after an answer, never over one
            turn.set("first_speech", speaker.first_speech_seconds())
    except (Interrupted, cancel.Stopped):
        pass  # handled below
    except cancel.GaveUp:
        print(f"Jarvis: {GAVE_UP}")
        trace.write(confirm.current(), text, GAVE_UP, "text")
        if speaker:
            speaker.speak(GAVE_UP)
            speaker.wait()
        return None
    except Exception as err:  # e.g. quota or network; keep the loop alive
        print(f"Jarvis: Sorry, something went wrong ({err})")
        if speaker:
            said = getattr(err, "sentence", None) or health.sentence(err)
            # ONE sentence: what failed and why. After a half answer it is added to it: speak() would forget what you already heard
            (speaker.speak_part if spoken else speaker.speak)(said)
            speaker.wait()
        interruptlog.log("error", trigger=f"{type(err).__name__}: {err}", heard=text, sentences_spoken=len(spoken))
        return None
    finally:
        if cues:
            cues.stop_thinking()  # covers an error or a tool-only answer where no word ever played
        if barge:
            barge.stop()
    first_audio = speaker.first_audio_time() if speaker and hasattr(speaker, "first_audio_time") else None
    if first_audio is not None:
        turn.mark("first_audio", first_audio)
    if wake_at is not None and first_audio is not None:
        turn.set("wake_to_first_audio", first_audio - wake_at)  # "hey jarvis" heard -> first sound of the reply
    stopped = stopflag.is_stopped()
    if stopped:
        print(f"(stopped: {stopflag.reason()})")
        if speaker:
            speaker.interrupt()  # silence now, and drop the sentences still queued
        brain.mark_interrupted(text, speaker.played_text() if speaker else "")
        if barge and not barge.interrupted:
            turn.set("stopped", 1)
        turn.save(text)
        return None  # the loop clears the flag when it has moved to its next state
    cut = bool(barge and barge.interrupted)
    why = (getattr(barge, "last_trigger", None) or {}) if cut else {}
    interruptlog.log("interrupted" if cut else "finished", trigger=why.get("kind") or ("unknown" if cut else None), details=why or None,
                     heard=text, sentences_spoken=len(spoken), sentences_heard=len(getattr(speaker, "_played", []) or []) if speaker else None)
    if barge and barge.interrupted:
        print("(interrupted)")
        brain.mark_interrupted(text, speaker.played_text())
        turn.set("barge_in_stop", barge.stop_seconds)
    turn.save(text)
    line = turn.stage_line()
    if line and not (barge and barge.interrupted):
        print(line)
    if barge and barge.interrupted:
        return None
    return answer  # the wake loop uses it to spot his own echo in a follow-up


def warm_up(stt, speaker):
    """Say one word to ourselves at start-up. The first Piper synthesis and the first real Whisper run are slower
    than every later one (loading, caches), so they happen now instead of during your first question."""
    try:
        if speaker is not None:
            chunks = list(speaker.voice.synthesize("Ready."))
            audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768
            n = int(len(audio) * SAMPLE_RATE / chunks[0].sample_rate)
            stt.transcribe(np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32))
        else:
            stt.warm()
    except Exception as err:  # a warm-up is only an optimisation
        print(f"(Warm-up skipped: {err})")


def start_dashboard_scan():
    """Scan the PC in the background while the models load, so the summary is ready when Jarvis is."""
    from concurrent.futures import ThreadPoolExecutor
    from .dashboard import CACHE
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dashboard")
    future = pool.submit(CACHE.get)
    pool.shutdown(wait=False)
    return future


CRASH_SENTENCE = "Sorry, I restarted, please ask again."


def announce_dashboard(future, speaker):
    """At startup, say ONLY urgent news (see checks.urgent), once, before the first question. Nothing urgent = silence.
    Any problem is one printed line: the dashboard must never stop Jarvis starting.
    After a crash the supervisor restarts us with JARVIS_AFTER_CRASH=1: then ONLY the one sorry sentence is said, no summary."""
    if os.getenv("JARVIS_AFTER_CRASH") == "1":
        os.environ.pop("JARVIS_AFTER_CRASH", None)  # once
        print(f"Jarvis: {CRASH_SENTENCE}")
        if speaker:
            speaker.speak(CRASH_SENTENCE)
            speaker.wait()
        return
    if future is None or config.DASHBOARD_STARTUP == "off":
        return
    try:
        from .dashboard import checks, announced
        text = checks.urgent_summary(future.result(timeout=config.DASHBOARD_WAIT), config.DASHBOARD_WATCH_SERVICES)
        if text is None:
            print("(System check: nothing urgent)")
            return
        if not announced.should_speak(text, config.DASHBOARD_REPEAT_HOURS):
            print(f"(System check, already told you: {text})")
            return
    except Exception as err:
        print(f"(System check skipped: {err or 'the scan took too long'})")
        return
    print(f"Jarvis: {text}")
    if speaker and not quiet.hold_unasked():
        speaker.speak(text)
        speaker.wait()  # finish before the wake word starts listening, or the mic hears him


def announce_mode(brain, speaker):
    """Say once when Jarvis goes offline (what still works, what does not) or comes back online."""
    note = brain.take_notice() if hasattr(brain, "take_notice") else None
    if not isinstance(note, str):
        return
    print(f"Jarvis: {note}")
    if speaker and not quiet.hold_unasked():
        speaker.speak(note)
        speaker.wait()


def announce_selfcheck(speaker):
    """Once a day when autostart runs him: one sentence only if something got worse (jarvis/selfcheck.py)."""
    try:
        from . import selfcheck
        text = selfcheck.daily()
    except Exception as err:
        print(f"(Self-check skipped: {type(err).__name__})")
        return
    if text:
        print(f"Jarvis: {text}")
        if speaker and not quiet.hold_unasked():
            speaker.speak(text)
            speaker.wait()  # before the wake word listens, or the mic hears him


def timer_notifier(speaker):
    """When a timer ends: print it, and say it as soon as Jarvis is not in the middle of talking."""
    def ring(text):
        print(f"Jarvis: {text}")
        if speaker:
            while speaker.is_speaking():
                time.sleep(0.5)
            speaker.speak(text)
            if quiet.is_urgent():
                speaker.wait()  # sound stays allowed until the last word of it has played
    return ring


def text_confirmer(question):
    answer = input(f"Jarvis: {question} (yes/no) ")
    verdict = confirm.meaning(question, answer)
    if verdict is None:
        verdict = confirm.meaning(question, input("Jarvis: Yes or no? "))
    return verdict is True


SHORT_ANSWER_SECONDS = 0.8  # "yes", "no", "yes please": too short for a voiceprint to be sure either way


_EARLY_ANSWER = {"yes", "yeah", "yep", "ja", "ee", "eya"} | confirm.NO  # not "ok" or "sure": Whisper invents those from echo and noise


def early_answer(text, question) -> bool:
    """An answer given over his question counts only when it is plainly yes or no and holds none of the question's words.
    WHY: that is what keeps his own voice from ever answering for you."""
    words = set(re.findall(r"[a-z']+", (text or "").lower())) - {"please", "jarvis", "do", "it"}
    return bool(words) and words <= _EARLY_ANSWER and not words & set(re.findall(r"[a-z']+", question.lower()))


ANSWER_SECONDS = 10.0  # how long he waits for your yes or no to start


def answer_recorder(listener):
    """How a yes/no answer is recorded: longer to start than a request, and a quiet voice lifted."""
    return functools.partial(listener.record_request, no_speech_timeout=ANSWER_SECONDS, boost=True)


def answer_tape(listener, barge=None):
    """For voice_confirmer: speak the question and record the answer on ONE stream (jarvis/answer.py)."""
    def tape(speaker, line):
        import numpy as np

        from . import answer, echo
        from .gain import AutoGain
        lift = AutoGain(block_seconds=answer.STEP)  # WHY: a quiet "yes" scores 0.3 on the voice detector unlifted
        if getattr(listener, "gain", None) is not None:
            lift.level = listener.gain.level

        def lifted(frame):
            return lift.apply(np.clip(frame * 32768.0, -32768, 32767).astype(np.int16)).astype(np.float32) / 32768.0
        if barge is not None:
            barge.hands_off = True  # one reader decides what your voice over the question means
        try:
            with listener._listen("float32") as stream:
                frames, over = answer.record(stream, speaker, listener.vad, lambda: speaker.speak(line), echo.headphones(),
                                             ANSWER_SECONDS, lifted)
        finally:
            if barge is not None:
                barge.hands_off = False
        if not frames:
            return np.zeros(0, dtype=np.float32), over
        print(f"[answer] {len(frames) * answer.STEP:.1f} s recorded" + (", you spoke over the question" if over else ""))
        return np.concatenate([lifted(f) for f in frames]), over

    def watch():
        """Keep listening after the answer. Returns a function that stops and hands over the speech heard since."""
        import numpy as np

        from . import answer
        from .gain import AutoGain
        done, heard = threading.Event(), []

        lift = AutoGain(block_seconds=answer.STEP)  # a quiet "no" counts as much as a quiet "yes"
        if getattr(listener, "gain", None) is not None:
            lift.level = listener.gain.level

        def lifted(frame):
            return lift.apply(np.clip(frame * 32768.0, -32768, 32767).astype(np.int16)).astype(np.float32) / 32768.0

        def run():
            try:
                with listener._listen("float32") as stream:
                    heard.extend(lifted(f) for f in answer.until(stream, listener.vad, done))
            except Exception as err:
                print(f"(could not keep listening: {err})")
        thread = threading.Thread(target=run, daemon=True, name="answer-watch")
        thread.start()

        def stop():
            done.set()
            thread.join(2.0)
            return np.concatenate(heard) if heard else np.zeros(0, dtype=np.float32)
        return stop
    tape.watch = watch
    return tape


def voice_confirmer(listen, stt, speaker, barge=None, tape=None):
    """Ask out loud, then listen for the answer with the same method as normal requests.
    If you start answering while he is still asking, the barge-in watcher cuts the question off and hands over what you
    said so far (`barge.take_answer_prefix()`), and recording simply continues from there."""
    def read_out(line):
        """Say `line`, listening while it is read. Returns what you said over it (empty: nothing)."""
        own = barge is not None and not barge.watching()  # Live: nothing else is listening while the question is read
        if own:
            barge.start(speaker)
        speaker.speak(line)
        speaker.wait()
        prefix = barge.take_answer_prefix() if barge else []
        if own:
            barge.stop()
        if not len(prefix):
            time.sleep(max(config.FOLLOWUP_SETTLE, config.SPEAK_COOLDOWN))  # his last words still ring in the room
        return prefix

    def ask(question, watching):
        # WHY "Shall I?" and not "yes or no": the words he says can then never be mistaken for your answer
        prompt = f"{question} Shall I?"
        print(f"Jarvis: {prompt}")
        use_tape = tape is not None and speaker is not None
        hear = stt.transcribe_answer if use_tape else stt.transcribe
        prefix = read_out(prompt) if speaker and not use_tape else []
        early = None
        if len(prefix):
            audio = listen(prefix)
            over = stt.transcribe(audio) if len(audio) else ""
            if early_answer(over, prompt):
                early = (audio, over)
            else:
                time.sleep(max(config.FOLLOWUP_SETTLE, config.SPEAK_COOLDOWN))
        verifier = speakerid.current()
        if verifier is None and config.SPEAKER_VERIFY and config.SPEAKER_PRINT.exists():
            print("Jarvis: I cannot check that it is your voice (the speaker lock did not load), so that is a no.")
            confirm.no_answer("I could not check that the answer was you")
            return False  # you have enrolled: an unchecked voice never approves a delete or a send
        line, text, verdict = prompt, "", None
        spoken_lines, raw = [prompt], [""]

        def yours(audio, written=None):
            """What you said in `audio`: his own words, coming back through the microphone, are taken out first."""
            from . import echo
            raw[0] = hear(audio) if written is None else written
            if confirm.longest_own(raw[0], spoken_lines) >= confirm.OWN_RUN:
                echo.heard_himself()  # measured, not guessed from the device's name: cancel the echo from now on
            mine = confirm.without_own(raw[0], spoken_lines)
            if mine != raw[0]:
                print(f"(that was my own voice: {raw[0]!r})")
            return mine

        def once_more(words):
            nonlocal line
            print(f"Jarvis: {words}")
            line = words
            spoken_lines.append(words)
            if speaker and not use_tape:
                speaker.speak(words)
                speaker.wait()
                time.sleep(max(config.FOLLOWUP_SETTLE, config.SPEAK_COOLDOWN))

        def later():
            """What came after the answer: False a "no", True a clear yes in your voice, None nothing that settles it."""
            after = watching.pop()() if watching else []
            if not len(after):
                return None
            words = yours(after)
            if words and (confirm.says_no(words) or stopflag.is_stop_phrase(words)):
                print(f"You: {words}")
                request.said_no(words)
                return False
            if confirm.plain_yes(words):
                who = verifier.check(after, "confirm") if verifier is not None else None
                if who is None or who.ok:
                    print(f"You: {words}")
                    return True
            return None

        for attempt in (1, 2):
            status.publish("listening")  # tray goes green: your yes/no is wanted now
            if use_tape:
                from . import echo
                audio, over = tape(speaker, line)
                said = None
                if confirm.question_unheard():
                    confirm.no_answer("you could not have heard the question")
                    return False
                watch = getattr(tape, "watch", None)
                if watch and len(audio):
                    watching.append(watch())
                # WHY: on loudspeakers his own words may be in what was recorded over him; only a plain yes or no counts there
                mine = yours(audio) if len(audio) else ""
                shared = set(re.findall(r"[a-z']+", mine.lower())) & set(re.findall(r"[a-z']+", line.lower()))
                if over and len(audio) and (shared or not echo.headphones()) and not early_answer(mine, line):
                    audio = audio[:0] if mine else audio  # nothing of yours in it: handled below
                    mine = ""
                said = mine if len(audio) else None
            else:
                (audio, said), early = (early or (listen(), None)), None
            status.publish("thinking")
            if not len(audio):
                print("You: (heard nothing)")
                if attempt == 1:
                    once_more("I did not hear you. Yes or no?")
                    continue
                confirm.no_answer("I heard no answer")
                return False  # no yes: nothing changes, and it is not recorded as your "no"
            who = verifier.check(audio, "confirm") if verifier is not None else None
            if who is not None and not who.ok and who.voiced >= SHORT_ANSWER_SECONDS:
                print("You: (not your voice, counts as no)")
                confirm.no_answer("the answer was not in your voice")
                return False  # a TV saying "yes" must never approve opening an app or deleting a note
            text = said if use_tape else yours(audio, said)  # an answer over the question is already written down
            cut = bool(raw[0]) and not text
            if who is None or (who.ok and text):
                verdict = None if correction.parse(text) else confirm.meaning(question, text)
                afterwards = later()
                if afterwards is False:
                    return False
                if afterwards and verdict is None and not correction.parse(text):
                    verdict, text = True, "yes"
                if attempt == 1 and verdict is None and not correction.parse(text):
                    # WHY the same question again: if all that came back was his own voice, you may never have heard it
                    once_more(prompt if cut else "I did not get that. Yes or no?")
                    continue
                break
            if confirm.says_no(text):
                request.said_no(text)
                return False
            if attempt == 2:
                print("You: (could not check that answer, counts as no)")
                confirm.no_answer("I could not check that the answer was you")
                return False
            if later() is False:
                return False
            # WHY ask again: a lone "yes" is too short for a voiceprint; a longer answer can be checked. The check stays.
            once_more('I could not check that. Say "yes, go ahead please", or "no".')
        print(f"You: {text or '(heard nothing)'}")
        if verdict is False and not correction.parse(text):
            request.said_no(text)
        if correction.parse(text):
            confirm.set_correction(text)  # "no, I said X": this question is a no, and X is handled next
            return False
        if verdict is None:  # nothing you said is never your "no"
            confirm.no_answer("I did not understand the answer" if text else "I heard no answer")
        return verdict is True

    def ask_and_listen_on(question):
        watching = []
        try:
            return ask(question, watching)
        finally:
            for stop in watching:
                stop()
    return ask_and_listen_on


def make_stop_handler(speaker):
    """What Esc twice does in the Whisper / Gemini text / Ollama paths: stop the request being worked on, and the voice."""
    def on_stop(reason):
        if stopflag.request_stop_if_busy(reason):
            print(f"[stop] {reason}")
            if speaker:
                speaker.interrupt()
    return on_stop


def start_stop_keys(speaker):
    """Esc twice (and the mouse pause) for every mode except Live, which has its own (live.py)."""
    from .interrupt import InputWatcher
    watcher = InputWatcher(make_stop_handler(speaker))
    if watcher.start():
        print("Esc twice stops him while he thinks or talks.")
    return watcher


def text_loop(brain, speaker, dashboard=None):
    print("Jarvis online. Type 'quit' to exit.")
    announce_dashboard(dashboard, speaker)
    announce_mode(brain, speaker)
    confirm.set_confirmer(text_confirmer)
    confirm.set_judge(getattr(brain, "answers_yes", None))
    while True:
        try:
            text = identity.heard(input("You: ").strip())
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.lower() in {"quit", "exit"}:
            break
        reply(brain, text, speaker)


def voice_loop(brain, speaker, dashboard=None, captions=None):
    # Imported here so text mode works even without the audio packages installed.
    from .audio import record_while_held
    from .stt import Transcriber

    print("Loading Whisper (first run downloads ~500MB)...")
    stt = Transcriber()
    stt.want_words = captions is not None  # word confidences, to grey the words it was unsure of
    warm_up(stt, speaker)
    print(f"Whisper ready on {stt.device}. Hold F9 to talk, release to send. Ctrl+C to quit.")
    # For yes/no questions you also answer by holding F9
    confirm.set_confirmer(voice_confirmer(record_while_held, stt, speaker))
    confirm.set_judge(getattr(brain, "answers_yes", None))
    announce_dashboard(dashboard, speaker)
    announce_mode(brain, speaker)
    while True:
        try:
            audio = record_while_held()
        except KeyboardInterrupt:
            break
        if len(audio) == 0:
            continue
        turn = latency.Turn()
        turn.mark("vad_end")  # releasing F9 is the end of your speech: no endpoint wait in this mode
        turn.set("record", len(audio) / SAMPLE_RATE)  # length of your speech; the wait for the key isn't "latency"
        try:
            with stopflag.busy(), turn.step("transcribe"):
                text = cancel.run(lambda: stt.transcribe(audio))  # Esc twice ends the wait
        except cancel.Stopped:
            print(f"(stopped: {stopflag.reason()})")
            stopflag.clear()
            continue
        if not text:
            print("(heard nothing)")
            continue
        print(f"You: {text}")
        if captions:
            captions.heard(text, stt.caption_words())
            captions.reply_begin()
        reply(brain, text, speaker, turn)


def wake_loop(brain, speaker, barge=None, backchannel=None, dashboard=None, captions=None, live=None):
    from .wake import WakeListener
    from .stt import Transcriber

    print("Loading wake word + Whisper (first run downloads models)...")
    listener = WakeListener()
    stt = Transcriber()
    mic = share_mic(listener, stt, barge)
    watch_mic(mic, listener, speaker)
    if captions:
        stt.want_words = True
        captions.attach_mic(mic)  # live words while you talk
        captions.shares_cpu = lambda: stt.device == "CPU"  # on the GPU the live words must not delay the real transcription
    warm_up(stt, speaker)
    print(f"Whisper ready on {stt.device}. Say 'hey jarvis'. Ctrl+C to quit.")
    speakerid.current()  # loads your voiceprint now (and says if the speaker lock is on), so the first request is not slow
    if barge:
        print("Barge-in on: say \"hey jarvis\" (or \"stop\") over him, or press Esc twice, to stop him. Talking over him needs your voice enrolled, or TALK_OVER=1 with headphones.")
    if backchannel:
        backchannel.prepare()
        print("Backchannels on: a quiet 'mm-hm' if you talk for a long time.")
    # For yes/no questions there is no wake word: just answer after Jarvis finishes asking
    # (and no backchannel there: only the main request below gets one)
    confirm.set_confirmer(voice_confirmer(answer_recorder(listener), stt, speaker, barge, answer_tape(listener, barge)))
    confirm.set_judge(getattr(brain, "answers_yes", None))
    announce_dashboard(dashboard, speaker)  # before the loop starts listening
    announce_mode(brain, speaker)
    # looked up at call time (not captured) so tests can swap reply()
    if live:
        from .live import LiveVoiceLoop
        live.judge = brain.is_ending
        live.sure = brain.is_surely_ending
        live.local_handler = localcmd.try_plain  # whole-sentence commands run on the PC, Gemini's own answer for them is dropped
        live.local_matcher = localcmd.plain
        if "--offline" not in sys.argv:
            from . import connectivity
            live.net_check = lambda: connectivity.reachable(timeout=0.8)
        live.transcribe = stt.transcribe  # second hearing of the same words, checked before a risky action
        live.local_speak = (lambda a: (speaker.speak(a, local=True), speaker.wait_local())) if speaker else None
        # WHY not only with a local voice: with Piper off, Google Live still has to read the exact line
        live.one_voice = True  # timers, warnings and yes/no questions too: his Live voice reads them
        if speaker:
            speaker.divert = live.announce
            speaker.divert_level, speaker.divert_stop = live.voice_level, live.hush
        from silero_vad_lite import SileroVAD
        live.vad_factory = lambda: SileroVAD(16000)  # notices speech that Google never reacts to
        from .echo import talk_over
        live.echo_factory = lambda: talk_over(SileroVAD(16000))  # you can talk over him
        if stt.device != "CPU":  # on the CPU this would slow everything else down
            from .tools import apps
            live.ahead = (stt.transcribe_plain, apps.named_first)
        live.captions = captions  # subtitles follow Live's transcripts (None when captions are off)
        loop_cls, extra = LiveVoiceLoop, {"live": live, "mic": mic}
        if getattr(listener, "wake", None) is not None:
            live.interrupt_factory = live_voice_stop(listener, stt, live)
        from .interrupt import InputWatcher
        live.input_watcher_factory = lambda on_stop: InputWatcher(on_stop)  # Esc twice + mouse pause
        live.camera_factory = make_cam_sight
        if config.SIGHT and config.PC_CONTROL:
            live.sight_factory = make_sight
            print("Screen sight on while a PC task runs in Live (about 1 picture/s, memory only, paused on password and bank pages). SIGHT=0 turns it off.")
        print(f"Online ears: Gemini Live ({config.LIVE_MODELS[0]}) after the wake word; Whisper when offline or if it fails.")
    else:
        loop_cls, extra = VoiceLoop, {}
    if getattr(listener, "wake", None) is not None:
        make_stop = live_voice_stop(listener)
        extra["stop_watcher"] = lambda on_stop: make_stop(mic, on_stop)  # "hey jarvis" while Whisper transcribes
    loop_cls(brain, speaker, listener, stt, lambda *a: reply(*a), barge, backchannel,
             on_window_open=window_beep(speaker), captions=captions, **extra).run()


def _mic_name() -> str:
    """The microphone picked with run.ps1 -Mode mic (data\\mic.json), for the advice about it."""
    try:
        return str(json.loads((config.DATA_DIR / "mic.json").read_text(encoding="utf-8")).get("name", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def share_mic(listener, stt, barge=None, mic=None):
    """ONE mic stream for wake word, recorder, follow-up window and barge-in, opened now and never reopened.
    Also lets the wake listener use Whisper as a second way to hear "jarvis"."""
    from .mic import SharedMic
    mic = (mic or SharedMic(recover=True)).start()  # `mic` is given only by the human-like test (a microphone that plays audio files)
    try:
        from . import micpick
        time.sleep(0.6)  # a moment of audio, so the line can say how loud the room is
        print(micpick.startup_report(level=getattr(mic, 'last_level', None)))
    except Exception:
        pass
    from . import failures
    failures.start(mic)  # off unless RECORD_FAILURES=1
    listener.mic = mic
    listener.transcribe = getattr(stt, "transcribe_plain", stt.transcribe)
    if barge is not None:
        barge._open_stream = mic.stream
        if barge.mode == "wake" and getattr(listener, "wake", None) is not None:
            from .bargein import WakeInterrupt
            # The wake model is idle while he speaks, so the interrupt detector borrows it (reset at every start).
            barge.interrupt_detector = WakeInterrupt(
                functools.partial(_wake_score, listener), listener.wake.reset,
                boost=lambda chunk: listener._boost(chunk, speech=False))
            if config.WORD_STOP:  # the Whisper backup: "stop" / "jarvis" heard as words (his own words are filtered out)
                barge.word_stop_factory = lambda on_stop, spoken: word_stop_watcher(mic, listener, stt, on_stop, spoken)
    from . import names
    names.warm()
    if (problem := health.disk_problem()):
        print(f"(Disk: {problem})")
    return mic


def watch_mic(mic, listener, speaker):
    """Say once, with the fix, when the microphone is wrong, muted, too quiet or distorting."""
    from . import michealth, micpick
    health = michealth.MicHealth(lambda words: speaker.speak(words) if speaker and not quiet.hold_unasked() else None)
    if (config.MIC_DEVICE or micpick.saved_choice()) and micpick.device_index() is None:
        health.tell("wrong_device")
    health.watch(mic)
    listener.health = health
    return health


def make_cam_sight(send, notify):
    """The webcam watcher of one Live conversation. It does nothing until you ask him to see what you see."""
    from . import camsight
    from .tools import pc
    return camsight.CamSight(send, notify=notify, elements=lambda: pc._elements)


def make_sight(send, active):
    """The screen watcher of one Live conversation: pictures go to `send`, only while `active()` (a PC task is running)."""
    from . import look, sight
    from .tools import pc
    return sight.Sight(send, active, elements=lambda: pc._elements, sign=(sight.TkSign() if config.SIGHT_SIGN else None) if look.classic() else look.Sign(sight.TkSign))


def _wake_score(listener, chunk):
    """The "hey jarvis" score used to interrupt him. 0 under another name: then only the word check can stop him."""
    key = getattr(listener, "key", "hey_jarvis")  # your own trained model has its own name
    return 0.0 if identity.is_custom() and key == "hey_jarvis" else listener.wake.predict(chunk)[key]


def live_voice_stop(listener, stt=None, live=None):
    """The local voice stop that runs during a Live conversation (it can stop him while he talks or works).
    Two detectors on the same mic: the "hey jarvis" wake model (fast, needs a score of INTERRUPT_THRESHOLD) and the backup
    that asks Whisper whether a short phrase was "stop" or "jarvis" (see wordstop.py). The wake listener is idle during a
    Live conversation, so the detector borrows its wake model."""
    from .bargein import WakeInterrupt
    from .interrupt import VoiceStopWatcher

    def make(mic, on_stop):
        detector = WakeInterrupt(functools.partial(_wake_score, listener), listener.wake.reset,
                                 boost=lambda chunk: listener._boost(chunk, speech=False))
        words = None if stt is None else word_stop_watcher(mic, listener, stt, on_stop,
                                                           spoken=lambda: live.spoken_now() if live else "", long_talk=True)
        wake = VoiceStopWatcher(mic, detector, on_stop, words=words)
        if stt is None:
            return wake
        from .wordstop import Both
        return Both(wake, words)
    return make


def word_stop_watcher(mic, listener, stt, on_stop, spoken, long_talk=False):
    """The Whisper backup stop (None when WORD_STOP=0). The same gain the wake word uses lifts a quiet mic for Whisper too."""
    if not config.WORD_STOP:
        return None
    from .wordstop import WordStopWatcher

    def boost(audio):
        pcm = np.clip(np.asarray(audio, dtype=np.float32) * 32768.0, -32768, 32767).astype(np.int16)
        return listener._boost(pcm, speech=False).astype(np.float32) / 32768.0
    return WordStopWatcher(mic, getattr(stt, "transcribe_plain", stt.transcribe), on_stop, spoken=spoken, boost=boost,
                           long_talk=long_talk, # WHY not on the processor alone: this look never stops running, and there it starved the microphone and the line
                           told=None if getattr(stt, "device", "CPU") == "CPU" else getattr(stt, "transcribe_told", None))


def start_captions(speaker, argv):
    """The subtitle bar: wake and voice modes only (text mode already shows everything on screen).
    --no-captions skips it for this run; otherwise it opens and the .env / tray switch decides whether it shows."""
    if "--no-captions" in argv or not ("--wake" in argv or "--voice" in argv):
        return None
    from . import captions
    bar = captions.start()
    if bar and speaker is not None:
        speaker.on_sentence_start = bar.reply_sentence  # his words appear as each sentence starts playing
    if "--captions" in argv:
        captions.set_enabled(True)  # --captions = show them this time and from now on
    return bar


def window_beep(speaker):
    """The "talk now" beep when the follow-up window opens (None = no beep)."""
    cues = getattr(speaker, "cues", None)
    if config.FOLLOWUP_BEEP and cues is not None and hasattr(cues, "beep_async"):
        return cues.beep_async
    return None


_instance_lock = None


def state(message):
    print(f"[state] {message}")


def single_instance():
    """Only one Jarvis at a time, in EVERY mode that uses the mic or the voice (two of them = two voices answering).
    The lock is an OS file lock, so it vanishes when the program ends, even after a crash: it can never be left stale."""
    return runtime.exit_if_already_running()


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
    from . import logtee
    logtee.install()  # everything printed also goes to logs\jarvis.log (rotating, keys and passwords hidden)
    unknown = [a for a in sys.argv[1:] if a not in KNOWN_FLAGS]
    if unknown:  # a typo like --voce would otherwise silently start text mode
        sys.exit(f"Unknown option: {' '.join(unknown)}\nValid options: {' '.join(sorted(KNOWN_FLAGS))}")
    if "--latency" in sys.argv:  # no Gemini key needed just to read the log
        print(latency.summary())
        print(stages.report())
        return
    for flag in ("--barge-in", "--backchannel"):
        if flag in sys.argv and "--wake" not in sys.argv:
            sys.exit(f"{flag} only works together with --wake (the mic is open all the time there).")
    if "--barge-in" in sys.argv and "--no-barge-in" in sys.argv:
        sys.exit("Pick one: --barge-in or --no-barge-in.")
    if "--captions" in sys.argv and "--no-captions" in sys.argv:
        sys.exit("Pick one: --captions or --no-captions.")
    global _instance_lock
    if not ("--mute" in sys.argv and "--voice" not in sys.argv and "--wake" not in sys.argv):
        _instance_lock = single_instance()  # before the slow model loading; text mode with --mute makes no sound, so it may share
    if "--selftest" in sys.argv:  # walks you through every scenario out loud; builds its own parts
        from . import selftest
        sys.exit(selftest.main(sys.argv))
    dashboard = start_dashboard_scan() if "--dashboard" in sys.argv else None
    from . import backup
    first = identity.first_start()  # before anything creates the files that say "used before"
    backup.start()  # before anything reads the database or your settings: a broken one is put back first
    if first and "--wake" in sys.argv:
        identity.asked()  # asked once, never again
        from . import appwindow
        print("First start: give your assistant a name and a voice in the window that opens (Settings), or keep Jarvis.")
        appwindow.launch("settings")
    # --offline: local Ollama model first, Gemini only if Ollama isn't running
    from . import connectivity
    config.FORCE_OFFLINE = "--offline" in sys.argv
    brain = Brain(fresh="--new" in sys.argv, prefer="ollama" if "--offline" in sys.argv else None,
                  check_online=connectivity.reachable if "--offline" not in sys.argv else None)  # --new forgets chat history (facts and notes stay)
    print("Brain: " + " then ".join(b.name for b in brain.backends) + " (the first one that works answers)")
    speaker = load_speaker()
    from . import codewatch
    codewatch.start(speaker)  # tells you (once, when idle) if the code on disk becomes newer than this running copy
    if config.PC_CONTROL:
        from . import pcmcp
        pcmcp.warm_up()  # start the PC helper now, in the background, so the first screen look is not the slow one
    from .tools import timers
    timers.set_notifier(timer_notifier(speaker))  # a finished timer is spoken, not just printed
    timers.restore()  # the ones from before a restart
    from . import jobs
    jobs.restore()  # research a restart cut off is started again
    if "--dashboard" in sys.argv:  # the flag autostart passes: the quiet daily check runs before he starts listening
        announce_selfcheck(speaker)
    if "--wake" in sys.argv and (advice := hearing.mic_advice_once(device=_mic_name())):
        print(f"(Mic: {advice})")
        if speaker and not quiet.hold_unasked():
            speaker.speak(advice)
    from . import features
    from . import myrules
    myrules.ensure()  # data\my-rules.txt, so there is something to edit
    camera.off_at_start()
    hud.watch_camera_stop()
    hudpanels.publish_levels()
    features.start_background()
    from . import cliphistory
    cliphistory.start()
    if "--avatar" in sys.argv:  # optional face window; returns None (and says why) instead of ever failing
        from . import avatar
        avatar.start(speaker)
    captions = start_captions(speaker, sys.argv)
    if "--wake" in sys.argv:
        barge = None
        if barge_wanted(sys.argv):
            if speaker is None:
                if "--barge-in" in sys.argv:  # said only when you asked for it; the default stays quiet with --mute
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
        live = None
        if config.LIVE_ENABLED and config.GEMINI_API_KEY and not {"--no-live", "--offline"} & set(sys.argv):
            from .live import LiveSession
            live = LiveSession()
        if live is None:
            start_stop_keys(speaker)
        wake_loop(brain, speaker, barge, backchannel, dashboard, captions, live)
    elif "--voice" in sys.argv:
        start_stop_keys(speaker)
        voice_loop(brain, speaker, dashboard, captions)
    else:
        start_stop_keys(speaker)
        text_loop(brain, speaker, dashboard)
    print("Goodbye.")


if __name__ == "__main__":
    main()
