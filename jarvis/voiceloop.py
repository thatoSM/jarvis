"""The always-listening loop as an explicit state machine (see docs/VOICE_LOOP.md for the picture).

    IDLE --"hey jarvis"--> LISTENING --you pause--> THINKING --> REPLYING --done--> FOLLOWUP --silence--> IDLE
                                ^                                   |  (you talk over him)     |
                                +--------------- barge-in ----------+                          +-- you speak --> THINKING

Every change of state goes through VoiceLoop._enter(), which is the ONE place that cleans up after the old state:
hum off, no half-open barge-in watcher, a fresh request for the backchannel. The wake model and the voice detector are
reset by the listener itself every time it starts waiting (WakeListener.rearm). The loop takes its parts as arguments
(listener, speech-to-text, speaker...) so tests can run it with fakes and a script of what the "user" says."""
import time
from enum import Enum

from . import cancel, config, conversation, features, followup, guard, latency, localcmd, look, speakerid, status, stopflag


class State(Enum):
    IDLE = "idle"  # waiting for "hey jarvis"; only the wake model has the mic
    LISTENING = "listening"  # recording a request (after the wake word, or after a barge-in)
    FOLLOWUP = "follow-up"  # recording without a wake word, for FOLLOWUP_SECONDS
    THINKING = "thinking"  # speech-to-text; the mic is closed and the hum plays
    REPLYING = "replying"  # model + voice + barge-in watcher; confirmations happen inside this state


def state_line(message):
    print(f"[state] {message}")  # visible on purpose: shows when the mic is open without a wake word


class VoiceLoop:
    def __init__(self, brain, speaker, listener, stt, reply_fn, barge=None, backchannel=None,
                 sleep=time.sleep, clock=time.perf_counter, say=state_line, on_window_open=None, captions=None, stop_watcher=None):
        self.brain, self.speaker, self.listener, self.stt = brain, speaker, listener, stt
        self.reply_fn, self.barge, self.backchannel = reply_fn, barge, backchannel
        self.cues = getattr(speaker, "cues", None)
        self.sleep, self.clock, self.say = sleep, clock, say
        self.on_window_open = on_window_open  # called when the follow-up window opens: main.py beeps "talk now"
        self.captions = captions  # live subtitles (optional); they only watch, they never change what the loop does
        self.stop_watcher = stop_watcher  # factory(on_stop) -> watcher with start()/stop(): "hey jarvis" while Whisper works
        self.state = None
        self.trace = []  # (state, reason) for every change: the tests read it, and so can you when debugging
        self.prefix = None  # audio of the words that interrupted him: they start the next request
        self.last_answer = ""  # what he just said, to tell his own echo from a real follow-up
        self.wake_at = None
        self.asked_again = False  # "Sorry, say that again?" is asked once per wake, then he gives up quietly
        self.window_seconds = config.FOLLOWUP_SECONDS  # how long this follow-up window stays open

    # ---- the one place where states change ----
    def _enter(self, state, reason=""):
        self.trace.append((state, reason))
        self.state = state
        # tray icon colour: grey idle, green listening, blue thinking (speaking, orange, is published by the Speaker)
        status.publish({State.IDLE: "idle", State.LISTENING: "listening", State.FOLLOWUP: "listening",
                        State.THINKING: "thinking", State.REPLYING: "thinking"}[state])
        if self.cues:
            self.cues.stop_thinking()  # the hum belongs to THINKING only; it must never leak into a state with an open mic
        if self.barge and state in (State.IDLE, State.LISTENING, State.FOLLOWUP):
            getattr(self.barge, "stop", lambda: None)()  # the watcher lives only inside REPLYING
        if self.backchannel and state in (State.LISTENING, State.FOLLOWUP):
            self.backchannel.new_request()  # "mm-hm" counters start fresh for every request
        if state is State.IDLE:
            self.prefix = None  # an old interruption must not leak into the next wake-word request
            self.wake_at = None
        elif state is State.FOLLOWUP:
            self.wake_at = None
            self.sleep(config.SPEAK_COOLDOWN)  # echo guard: the mic stays ignored a moment after he stops, so his own tail is not "you"
            self.sleep(config.FOLLOWUP_SETTLE)  # he has stopped; let the room echo die before the mic opens
            self.say(f"follow-up window open for {self.window_seconds:g}s: no wake word needed")
            if self.on_window_open:
                self.on_window_open()
        if self.captions:
            if state in (State.LISTENING, State.FOLLOWUP):
                self.captions.listening()  # live words while you talk (CPU, tiny model)
            else:
                self.captions.stopped_listening()  # before Whisper starts: the two never compete for the CPU
            if state is State.REPLYING:
                self.captions.reply_begin()

    def run(self):
        self._enter(State.IDLE, "start")
        while True:
            try:
                self.step()
            except KeyboardInterrupt:
                break

    def step(self):
        """One pass: do what the current state does, then move to the next state."""
        if self.state is None:
            self._enter(State.IDLE, "start")
        if self.state is State.IDLE:
            self._wait_for_wake()
        else:
            self._record_and_answer()

    # ---- IDLE ----
    def _wait_for_wake(self):
        self.say("waiting for the wake word")
        if self.listener.wait_for_wake_word() is False:
            return  # a listener with a timeout gave up (selftest only); stay idle
        if getattr(self.listener, "woke_by", None) == "words":
            # Whisper heard "jarvis" (the backup way). If you said the request in the same breath, keep that audio.
            self.prefix = list(getattr(self.listener, "wake_prefix", []) or []) or None
            return self._woken("wake word (Whisper)")
        self._woken("wake word")

    def _woken(self, reason):
        self.wake_at = self.clock()
        self.asked_again = False
        warm = getattr(self.brain, "warm", None)
        if warm:
            warm()  # Ollama only: loads the model while you speak, so the first word of the answer is not waiting for it
        # WHY: the line to Google takes a second to open, and "hey Jarvis, what is nine plus four?" lost "what is nine"
        shared = getattr(self.listener, "mic", None)
        if reason == "wake word" and getattr(self, "live", None) is not None and hasattr(shared, "listen"):
            self.live.tail = shared.listen("float32").__enter__()
        if self.cues:
            # starts the ding and returns: the mic opens at once, so words said right after "hey jarvis" are not lost
            (getattr(self.cues, "chime_async", None) or self.cues.chime)()
        print("(listening...)")
        self._enter(State.LISTENING, reason)

    def _say_again(self):
        """Whisper heard speech but is not sure what it was. Say so out loud once, then listen again (no wake word needed)."""
        self.asked_again = True
        print(f"Jarvis: {guard.SORRY}")
        if self.speaker:
            self.speaker.speak(guard.SORRY)
            self.speaker.wait()
        self.sleep(config.SPEAK_COOLDOWN)
        self._enter(State.LISTENING, "unclear, asked again")

    def _start_stop_watcher(self):
        """"hey jarvis" heard while Whisper works stops the request (the mic is free then). None = not available."""
        if self.stop_watcher is None:
            return None
        try:
            watcher = self.stop_watcher(lambda reason: stopflag.request_stop_if_busy(reason))
            watcher.start()
            return watcher
        except Exception as err:
            print(f"(voice stop while thinking is off: {err})")
            return None

    def _after_stop(self):
        """A request was stopped. The model's thread is left to die on its own (stopflag.supersede marked it cancelled)."""
        reason = stopflag.reason() or "stopped"
        stopflag.clear()
        self.say(f"stopped ({reason})")
        if self.cues:
            self.cues.stop_thinking()
        if reason.startswith("voice"):
            return self._enter(State.LISTENING, "stopped by voice")  # you said "hey jarvis": he listens, no wake word needed
        return self._enter(State.IDLE, "stopped")

    # ---- LISTENING / FOLLOWUP ----
    def _record_and_answer(self):
        in_window = self.state is State.FOLLOWUP
        turn = latency.Turn()
        with turn.step("record"):  # includes the short pause that ends your sentence
            if in_window and hasattr(self.listener, "record_followup"):
                audio = self.listener.record_followup(self.window_seconds)  # starts on the barge-in rule
            elif in_window:
                audio = self.listener.record_request((), self.backchannel, no_speech_timeout=self.window_seconds)
            else:
                audio = self.listener.record_request(self.prefix or (), self.backchannel)
        self.prefix = None
        turn.mark("vad_end")  # the recorder is done: the stage clock for "what you wait" starts here
        turn.endpoint = config.ENDPOINT_SILENCE  # ...plus the quiet it waited for before it was sure
        if self.wake_at is not None and self.clock is time.perf_counter:
            turn.mark("wake", self.wake_at)  # same clock as wake_at: VoiceLoop's clock is time.perf_counter
        if len(audio) == 0:  # (nothing said: no "say that again", only a dropped request)
            if in_window:
                self.say("follow-up window closed: silence")
            else:
                print("(heard nothing)")
            return self._enter(State.IDLE, "silence")

        if in_window:
            level = followup.peak_level(audio)
            if level < config.FOLLOWUP_MIN_LEVEL:  # skip Whisper entirely: it would turn noise into words like "you"
                self.say(f"follow-up window closed: too quiet to be you (level {level:.4f} < {config.FOLLOWUP_MIN_LEVEL})")
                return self._enter(State.IDLE, "too quiet")
        health = getattr(self.listener, "health", None)
        if health is not None:
            gain = getattr(self.listener, "_gain_now", lambda: 1.0)()
            health.request(followup.peak_level(audio), gain)
        verifier = speakerid.current()
        if verifier is not None:  # speaker lock: TV and other people are dropped here, before Whisper or the brain ever see them
            with turn.step("speaker_check"):  # a named step, so it can never hide inside "other" in the latency line
                who = verifier.check(audio, "follow-up" if in_window else "request")
            if not who.ok:
                self.say(f"ignored: not your voice ({who.reason}, score {who.score:.2f}, {who.voiced:.1f}s of speech)")
                if not in_window:
                    print("(heard nothing)")
                return self._enter(State.IDLE, "not your voice")
        with turn.step("to_thinking"):  # captions stop, tray colour, hum: timed because captions once waited here for seconds
            self._enter(State.THINKING, "recorded")
        if self.cues:
            self.cues.start_thinking()  # the mic is closed now; the hum stops at the first word (or on any error)
        watcher = self._start_stop_watcher()
        try:
            with stopflag.busy(), turn.step("transcribe"):
                # in its own thread so Esc twice / "hey jarvis" can end the wait (Whisper itself cannot be interrupted)
                verdict = cancel.run(lambda: guard.transcribe_checked(self.stt, audio))  # Whisper's own confidence + the hallucination list
                heard = verdict.text if verdict.ok else ""
        except cancel.Stopped:
            if self.cues:
                self.cues.stop_thinking()
            return self._after_stop()
        except Exception:
            if self.cues:
                self.cues.stop_thinking()
            raise
        finally:
            if watcher:
                watcher.stop()
        self.say(f"heard {heard!r}" + (f" (peak level {followup.peak_level(audio):.4f})" if in_window else "")
                 + ("" if verdict.ok else f" [dropped: {verdict.reason}{' ' + repr(verdict.text) if verdict.text else ''}]"))  # in the selftest log: what Whisper made of it
        if self.captions and heard:
            self.captions.heard(heard, getattr(self.stt, "caption_words", lambda: None)())  # final words, mishearings greyed
        if verdict.unclear and not in_window and not self.asked_again:
            return self._say_again()  # real speech we could not read: ask, never guess
        text, had_wake = followup.strip_wake(heard) if heard else ("", False)
        if had_wake and not text:
            # "hey jarvis" said inside the window or right after a reply: it is a wake word, not a request
            if self.cues:
                self.cues.stop_thinking()
            return self._woken("wake word heard by the recorder")
        ignore = None
        if not text:
            ignore = "heard nothing"
        elif stopflag.is_stop_phrase(text):
            ignore = f"stop command ({text!r}): nothing is running, nothing to stop"  # never a request for the model
        elif in_window and followup.looks_like_echo(text, self.last_answer):
            ignore = f"that was his own echo ({text!r})"
        if ignore:
            if in_window:
                self.say(f"follow-up window closed: {ignore}")
            else:
                print("(heard nothing)")
            return self._enter(State.IDLE, ignore)

        print(f"You: {text}")
        if verdict.confidence and verdict.confidence < config.UNSURE_LOGPROB:
            localcmd.mark_unsure()
        if self.backchannel:
            turn.set("backchannels", self.backchannel.count)
        self._enter(State.REPLYING, "request")
        conversation.begin_reply()
        answer = self.reply_fn(self.brain, text, self.speaker, turn, self.barge, self.wake_at)  # blocks until speech ends (or you interrupt)
        if stopflag.is_stopped():
            return self._after_stop()  # Esc twice, or "hey jarvis" while he was thinking or working
        if self.barge and self.barge.interrupted:
            self._enter(State.LISTENING, "barge-in")  # no wake word and no ding: you are already talking
            look.now.counts["stops"] += 1
            self.prefix = self.barge.captured  # the recorder keeps these frames at the start of your request
        elif config.FOLLOWUP_SECONDS > 0:  # also after a failure: say it again without "hey Jarvis"
            self.last_answer = answer or ""
            # after a goodbye only a moment, in case you carry on
            self.window_seconds = min(config.FOLLOWUP_SECONDS, config.END_LINGER_SECONDS) if conversation.take_ended() else config.FOLLOWUP_SECONDS
            self._enter(State.FOLLOWUP, "reply finished" if answer else "reply failed")  # the mic stayed closed until reply() returned, so he never heard himself
        else:
            self.sleep(config.SPEAK_COOLDOWN)  # same echo guard before the wake word listens again
            self._enter(State.IDLE, "reply finished" if answer else "reply failed")
