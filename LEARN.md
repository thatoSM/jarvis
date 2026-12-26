# LEARN.md: follow one sentence through Jarvis

You say: **"Hey Jarvis... open Notepad."** This file follows that one request through the code, file by file, in the order the computer handles it. Read a section, open the file it names next to it, then do the small exercise **before** you open `LEARN_ANSWERS.md`. Getting it wrong is fine; trying first is how it sticks.

## How to use this (first time? start here)

1. Open PowerShell in the Jarvis folder and type `code .` (VS Code) or just open the folder in any editor.
2. Keep two windows side by side: this file and the Python file of the section you are on.
3. Use the editor's search (Ctrl+F, or Ctrl+Shift+F for the whole folder) to jump to the names in `backticks`.
4. Run things with the venv on: `.\.venv\Scripts\Activate.ps1` (setup.ps1 made it).
5. Do the exercise on paper or in a scratch file. Never edit a file on `main` for an exercise: run `git switch -c my-exercises` once, and throw the branch away when you are done.

Every file and function named here exists in the repo today (checked when this was written). Line numbers move, so I name functions, not lines.

## The whole trip on one page

```
mic.py       SharedMic: one microphone stream, shared by everyone
wake.py      WakeListener: waits for "hey jarvis" (model score, twice in a row)
wake.py      record_request: voice detector (VAD) records until you pause
stt.py       Transcriber: Whisper turns audio into text
guard.py     filter: is this text trustworthy, or a Whisper hallucination?
voiceloop.py VoiceLoop: the state machine that links every step
brain.py     Brain: Gemini (or local Ollama) writes the answer, may call a tool
tools/       open_app asks "Open notepad?" first (confirm.py), then opens it
streaming.py cuts the answer into sentences while it is still being written
tts.py       Speaker: Piper/Kokoro voice, one sentence at a time, to the speakers
```

Extras that watch the trip: `captions.py` (subtitles), `latency.py` (stopwatch), `status.py` (tray colour), `interruptlog.py` and `wakelog.py` (logs).

---

## 1. The microphone: `jarvis/mic.py`

A microphone gives you a stream of numbers: how far the speaker cone would move, 16,000 times a second. Jarvis reads it in **frames** of 512 numbers (32 ms). `FRAME` and `SAMPLE_RATE` at the top of `mic.py` say so.

The important idea is `SharedMic`. In early versions every part (wake word, recorder, interrupt watcher) opened its own stream. On Windows a freshly opened stream can be silent for a moment, so the first word you said was lost. Now **one** background thread (`SharedMic._run`) reads the mic forever and hands each frame to whoever has called `listen()`. A listener only gets audio from the moment it joined, so Jarvis's old speech can never leak into a new listener.

Also look at `_Listener.read`: if no audio arrives for `READ_TIMEOUT` (2 s) it raises an error. WHY: an unplugged mic should be a clear error, not a frozen assistant.

**Exercise 1.** In `mic.py`, how many milliseconds is one frame? Work it out from `FRAME` and `SAMPLE_RATE`. Then: what would you see in `SharedMic.opened` after a whole conversation, and why do the tests care?

## 2. The wake word: `jarvis/wake.py`, `WakeListener.wait_for_wake_word`

While idle, Jarvis does almost nothing but this loop. Each 80 ms block goes to **openWakeWord**, a small model that gives a score from 0 to 1 for "hey jarvis". Two rules decide a real wake:

- The score must reach `config.WAKE_THRESHOLD` (0.50). Raise it for fewer false wakes, lower it if he ignores you.
- It must do so `config.WAKE_FRAMES` (2) blocks **in a row** (the `streak` variable). One loud click makes one spike, not two.

There is a second route, "way 2" in the same function: if you say a short phrase and Whisper writes "jarvis" in it, that also wakes him (`_phrase_has_wake`).

Every wake is written to `data/wake-triggers.csv` by `wakelog.log_trigger`, with its score. If he wakes when nobody said anything, open that file and look at the scores: that is how you tune the threshold with facts instead of guesses.

While he is **speaking**, a different, stricter rule applies (the echo guard, section 7).

**Exercise 2.** Find `WAKE_THRESHOLD` in `config.py`. Your friend's TV makes him wake once a day with a score of about 0.55, and you say "hey jarvis" with scores between 0.60 and 0.90. Which value would you try, and what does it risk? Check your idea against the comment on that line.

## 3. Voice detector: `wake.py`, `record_request`

After the wake word he must know **when you stop talking**. A second tiny model, **silero VAD**, looks at each 32 ms frame and says how likely it is to be speech (`SPEECH_PROB = 0.5`). `record_request` keeps a counter `quiet`. Every voiced frame resets it to 0; every quiet frame adds 32 ms. When `quiet` reaches `SILENCE_END` (`config.ENDPOINT_SILENCE`) you are done and the audio goes on.

Other limits worth knowing: `NO_SPEECH_TIMEOUT` (5 s of nothing after the wake word means give up) and `MAX_SECONDS` (15 s cap). Short silence settings feel faster but can cut you off mid-sentence; that is the trade-off `ENDPOINT_SILENCE` controls.

The same VAD idea reappears when Whisper runs: `vad_filter=True` in section 4.

**Exercise 3.** If `ENDPOINT_SILENCE` is 0.8 and you pause 0.5 s between "open" and "notepad", what happens? What if you pause 1 s? Explain using the `quiet` counter, then say which setting you would pick for a person who talks slowly.

## 4. Speech to text: `jarvis/stt.py`, `Transcriber`

**Whisper** (via `faster-whisper`) turns the audio into text. `Transcriber.__init__` loads `large-v3-turbo` on the **GPU** when it is cool and has room (`WHISPER_DEVICE=auto`), and the small `small.en` model on the CPU otherwise, so your case stays safe. `transcribe_checked` is the method everything uses:

1. If the recording is empty or too quiet (`config.MIN_PEAK_LEVEL`), stop right here.
2. Call `self.model.transcribe(...)` with `vad_filter=True` (drop silence) and `condition_on_previous_text=False` (one wrong guess must not poison the next sentence).
3. Collect, for each segment, the text and three honesty numbers: `avg_logprob` (how sure), `no_speech_prob` (was it even speech) and `compression_ratio` (repeating loops look compressible).
4. Hand them to `guard.judge` (next section) and return a `Heard` object.

`warm()` runs Whisper once on silence at start-up so your first real question is not the slow one.

**Exercise 4.** Whisper returns a list of segments, not one string. Find where `stt.py` joins or lists them. Then: why is `condition_on_previous_text=False` safer for a voice assistant than the default? Answer in one sentence before checking.

## 5. The filter: `jarvis/guard.py`

Whisper has a famous flaw: given silence, a TV, or noise it will **invent** text, usually YouTube leftovers like "Thank you for watching" or "Subtitles by...". If those reached the LLM, Jarvis would answer something nobody said. `guard.judge` is the gatekeeper. It gives `Heard.reason` one of:

- `ok`: send it on.
- `unclear`: real speech but Whisper is unsure. Jarvis says `guard.SORRY` ("Sorry, say that again?") instead of guessing. This happens once per wake (`VoiceLoop.asked_again`).
- `empty`, `too_short`, `too_quiet`, `hallucination`: dropped silently.

Check the rules in order inside `judge`: loudness, voiced length (`MIN_SPEECH_SECONDS`), each segment (`segment_ok` uses `NO_SPEECH_MAX`, `LOGPROB_MIN`, `COMPRESSION_MAX`), then the phrase lists `HALLUCINATION_PHRASES` (whole utterance) and `HALLUCINATION_FRAGMENTS` (anywhere). A real sentence that merely contains "thank you" survives, because short filler is matched against the **whole** utterance only.

This file is pure functions: no mic, no model. That is why `tests/test_reliability.py` (class `GuardTests`) can check it in milliseconds.

**Exercise 5.** Without running anything, predict `guard.check_text(...).reason` for: (a) "Thank you for watching", (b) "Thank you for the tea", (c) "you". Then run them in `python` and compare.

## 6. The state machine: `jarvis/voiceloop.py`

Everything so far is glued together by `VoiceLoop`. It is always in exactly one `State`:

`IDLE` (waiting for wake word) → `LISTENING` (recording) → `THINKING` (Whisper) → `REPLYING` (LLM + voice) → `FOLLOWUP` (a short window where you may reply without saying "hey jarvis") → back to `IDLE`.

Read `_record_and_answer` top to bottom: it is your request's whole story. Notice:

- `turn = latency.Turn()` starts the stopwatch (section 9).
- After transcribing it calls `guard.transcribe_checked`, then `followup.strip_wake` (removes a leading "hey jarvis") and drops the request if it is nothing, an end phrase, or `looks_like_echo` (his own words coming back through the mic).
- Then `self._enter(State.REPLYING, ...)` and it calls `reply_fn`, which is `main.reply`.
- When the reply is over it goes to `FOLLOWUP`, or to `IDLE` after waiting `config.SPEAK_COOLDOWN`.

`_enter` is the **only** place states change, and it also does the clean-up (stop the hum, stop the interrupt watcher, publish the tray colour with `status.publish`: grey idle, green listening, blue thinking, orange speaking). One door in, one place to fix bugs. The diagram is in `docs/VOICE_LOOP.md`.

**Exercise 6.** In `State`, which state can you reach from `REPLYING` in the normal case? Which other one if you interrupt him (look for `barge.interrupted`)? Write the two arrows, then find them in `_record_and_answer`.

## 7. The brain, safely: `jarvis/main.py reply`, `jarvis/brain.py`, `jarvis/confirm.py`

`main.reply` is called with the clean text, e.g. `"open notepad"`. It starts the interrupt watcher (if on), then calls `brain.ask(text, on_sentence=say)`.

`Brain.ask` (in `brain.py`) does four things before the model sees your words:

1. `reset_if_idle`: if more than `config.CONTEXT_IDLE_SECONDS` (120 s) passed since the last question, the chat context is wiped, so an old topic cannot sneak into a new question. Saved notes and facts stay.
2. `confirm.begin_turn(text)`: opens a "turn" and remembers what was heard.
3. `intent.set_user_text(text)`: lets PC-report tools refuse unless you asked about the PC.
4. Picks a backend: `GeminiBrain` online, Ollama (`ollama_brain.py`) offline or after a failure.

The model does not run commands. It can only **pick a tool by name** from `ALL_TOOLS` (`tools/__init__.py`). For "open notepad" it picks `open_app` (`tools/apps.py`), which is wrapped in `@destructive("Open {app_name}?")`. That decorator lives in `confirm.py` and calls `confirm.ask`, which speaks:

> I heard: "open notepad". Open notepad? Say yes or no.

This is the **read-back**: a mishearing is caught before anything runs. The check is in the tool itself, so the model cannot talk its way around it. `confirm.is_yes` accepts only a short answer with a yes word and no no-word, so "yes... actually no" is a **no**, and a long ramble from the TV is also a no.

While he is **talking**, the echo guard decides who may interrupt. `BARGE_MODE` defaults to `"wake"`: only the wake word at a high score (`INTERRUPT_THRESHOLD` 0.70, twice, class `WakeInterrupt` in `bargein.py`) can stop him. His own voice, a TV, or someone else talking cannot. Every interruption is logged to `data/interruptions.jsonl` by `interruptlog.log`, with its trigger, so a cut-off can be explained rather than guessed.

**Exercise 7.** Open `confirm.py`. Without running it, what do `is_yes("yes please do it")`, `is_yes("yes, actually no")` and `is_yes("sure sure sure sure sure sure sure")` return, and why? (The last one hits `MAX_ANSWER_WORDS`.) Then run them.

## 8. The voice: `jarvis/streaming.py`, `jarvis/tts.py`

The answer is not waited for in full. `SentenceStreamer` (`streaming.py`) receives text pieces as the model writes them and `pop_sentences` cuts off each finished sentence, which `reply`'s `say` function passes to `Speaker.speak_part`. So the first sentence starts playing while the second is still being written. Note the rule: a mark counts as a sentence end only if a space follows, so "3.14" is not split.

`Speaker` (`tts.py`) is two worker threads joined by queues:

- `_synth_worker`: text → audio (Piper or Kokoro).
- `_play_worker`: plays audio, one sentence at a time.

So sentence 2 is being synthesised while sentence 1 plays. Look for `self._generation`: when you interrupt, `interrupt()` adds 1 to it, and everything queued before the interrupt is thrown away when its generation no longer matches. Without that counter an old sentence could start playing **after** you stopped him and talk over the new reply. `_play_lock` makes "is it still current?" and "start the sound" one step, for the same reason.

The mic is deliberately not used for the wake word until `speaker.wait()` returns and the cooldown passes, so he does not hear himself finish.

**Exercise 8.** Run `python -c "from jarvis import streaming; print(streaming.pop_sentences('It is 3.14 now. Next one is half wri'))"` and read the two parts of the result. Which part would be spoken now, and which waits for more text?

## 9. Watching the trip: latency, captions, tray

Three helpers observe without changing behaviour.

- **Stopwatch** (`latency.py`, class `Turn`): `mark("wake")`, `mark("vad_end")`, `mark("first_audio")` and `step("transcribe")`. After every spoken answer you see a line like `[latency] first sound 1.9s after you stopped = wait for silence 0.6 + Whisper 0.5 + model 0.5 + voice 0.2`. That is `Turn.stage_line`. Targets live in `config.LATENCY_TARGETS`. Run `.\run.ps1 -Mode latency` to see the history; the biggest number is the one worth fixing.
- **Subtitles** (`captions.py`): a click-through bar. `CaptionModel` holds what to show, `CaptionBar` draws it with tkinter, and `Captions.heard(...)` / `reply_sentence(...)` are called by the voice loop and `Speaker.on_sentence_start`. Words Whisper was unsure of (below `CAPTION_LOW_CONF`) are greyed, so you can **see** a mishearing. `CAPTIONS=0` in `.env` turns it off. Captions only watch: a crash there must never silence the voice (see the `try/except` around `on_sentence_start` in `tts.py`).
- **Tray colour** (`status.py`): `status.publish("speaking")` writes the state; the tray icon reads it.

Quiet by design: the system dashboard (`jarvis/dashboard/`) speaks only urgent items once at start-up, and `intent.py` stops the model from reporting on the PC unless you asked.

**Exercise 9.** Say a question to Jarvis with `-Mode wake` and read the `[latency]` line. Which of the four parts is biggest? Name one `.env` setting from `jarvis/config.py` (hint: `WHISPER_MODEL`, `ENDPOINT_SILENCE`) that could shrink it, and one downside.

---

## 10. Fix-first part 1: the Live API version and an honest doctor: `jarvis/genai_client.py`, `jarvis/doctor.py`
- Gemini Live is only served on the `v1beta` API. The SDK picks the version from `GOOGLE_GENAI_API_VERSION`, so a missing `.env` line broke Live. Now `live_client()` passes `HttpOptions(api_version="v1beta")` itself, for Jarvis and the doctor alike, and `google-genai` is pinned (3.12.0) so a surprise SDK update cannot change behaviour.
- "Not found" can mean two things: the model does not exist for your key, or the API version/SDK is wrong. The doctor asks `models.get` (a plain v1beta call): if the model is visible, it says WRONG API VERSION, otherwise MISSING MODEL.
- Gemini says 503 now and then, so the doctor tests the main model and the fallback. Main fails but fallback works = WARN; FAIL only if both fail.
- Interview line: "I made the config explicit in code instead of relying on an environment variable, and I made the health check able to tell two failures apart that look identical."

## 11. Fix-first part 2: enrolment hears the start of your sentence: `jarvis/enrol.py`
- Bug: it printed "Speak now!" and THEN spent 1 s measuring room noise, so the first words were lost. Now `measure_noise()` runs first (with "stay quiet"), then "Speak now!" is printed, then `record_phrase(ambient=...)` starts.
- Enrolment read the raw quiet mic, while live listening uses `AutoGain` (12-16x). `GainedStream` wraps the stream in enrolment with the same `AutoGain`, so the voiceprint is made from audio at the level the live check sees.
- A live bar `[#####-----]` redraws on one line with `\r`, so you can see the mic hears you.
- Interview line: "I made training and live use the same preprocessing; a mismatch there is a classic cause of a model that works in tests and not in real life."

## 12. Fix-first part 9: "my code is newer than me": `jarvis/codewatch.py`, `jarvis/tools/restart.py`
- After `git pull` the running Jarvis still holds the OLD code in memory, so a fix seems to do nothing. At start he remembers the newest modified time of every `.py` file; a background thread compares every 30 s.
- When the code is newer and he has been idle for 10 s, he says it once (and prints it). The sentence has no wake word in it, so his own voice cannot trigger him.
- "Restart yourself" calls the `restart_jarvis` tool, which asks yes/no first (like every action that ends something) and restarts after 3 s so he can finish talking. Under the tray supervisor he exits with code 75, which the supervisor treats as "start again now" and not as a crash; started by hand he launches a new `python -m jarvis` with the same options and exits.
- Interview line: "I used a distinct exit code as a tiny protocol between a process and its supervisor."

## 13. Fix-first part 3: a tool must never block the listening: `jarvis/live.py`, `_receive` and `_on_tool_call`

`_receive` is the loop that reads every message Google sends: your transcript, his audio, "tool call", "the tool call was cancelled". If it **awaits** a tool inline, it reads nothing until the tool ends, so "stop" and "no, do this instead" sit unread in the queue. The fix is one line of thinking: start the tool call as its own asyncio task (`asyncio.create_task(self._on_tool_call(...))`) and carry on reading. Three consequences you can explain in an interview:

- **Counters, not flags.** Two tool calls can now overlap, so `tool_running` is derived from `convo.tools_active` (a count) instead of being set True/False by whichever call finishes first.
- **Clean-up.** Tool tasks are kept in `convo.tool_tasks` and cancelled when the conversation ends, otherwise a task could outlive its session.
- **Two layers of "off the loop".** The task is asyncio; the tool function itself still runs in a daemon thread (`_run_one`), because a PC action blocks for seconds and asyncio must never block.

Test: `test_receive_loop_keeps_reading_while_a_tool_runs` sends "stop" while a 5-second tool runs and checks the conversation ends in under 3 s.

**Exercise 13.** Why would it be wrong to simply replace `tool_running = False` at the end of `_on_tool_call` by the same line if two calls overlap? (Answer: the first to finish would say "no tool running" while the second still runs, and the line would close or the mic would unmute too early.)

---

## 14. Fix-first part 10: a helper that stays hidden and heals: `jarvis/pcmcp.py`
- The PC helper (Windows-MCP) is a child process. It is started as a plain `python.exe` with the "no window" flag, so no console is ever created and there is nothing to hide afterwards (`tests/windows_console_smoke.py` checks this on a real Windows with Windows Terminal as the default).
- If a call fails with "connection closed", the helper died. `McpClient.call` restarts it ONCE (`auto_restarts` limit, reset after a success). A look (Snapshot, Wait...) is repeated; a click or typing is NOT repeated, because it may have happened already, and the error says to look at the screen first. No restart loop is possible.
- Interview line: "Retrying is only safe for idempotent operations; I split the tools into read-only and acting ones."

## 15. Fix-first part 11: choose his Live voice: `jarvis/livevoices.py`
- `LIVE_VOICE` in `.env` becomes `speech_config.voice_config.prebuilt_voice_config.voice_name` in the Live setup. Empty means Gemini's default voice, so nothing changes until you choose.
- `run.ps1 -Mode voices` asks Gemini Live to say one sentence in each of the 30 core voices (male and female, from Google's docs) and plays it; `-Gender female`, `-Voice Kore,Puck` and `-Extended` (gemini-4-live only) narrow it. A voice that fails is skipped, not fatal.
- `run.ps1 -Mode setvoice -Voice Kore` writes `LIVE_VOICE=Kore` into `.env` for you, keeping the other lines. The doctor warns about a name that is not a real voice.
- Interview line: "A default of 'do nothing' means a new feature cannot surprise the user; I made the change opt-in and one command to apply."

## 16. Fix-first part 4: stop works everywhere: `jarvis/cancel.py`, `stopflag.py`, `main.reply`

Before, only a Live conversation could be stopped. In the other paths (Whisper + Gemini text, or Ollama) a model call is one blocking network call: you cannot interrupt it from outside. The trick has three parts:

- **Wait in a thread, not in the call.** `cancel.run(fn)` runs the call in its own thread and waits in a 20 ms loop that also looks at the stop flag. A stop ends the *wait* at once, even though the model is still working.
- **Make the abandoned thread harmless.** It cannot be killed, so `stopflag.supersede()` marks it cancelled: its streaming raises `Interrupted` (`SentenceStreamer.feed`), `Brain._ask` refuses to try another backend or save its late answer, and any PC action it tries is refused (`CANCELLED`). That is why a stop works for Gemini and Ollama alike: the check sits in the shared code, not in each backend.
- **Only stop real work.** `stopflag.busy()` wraps one request. `request_stop_if_busy` ignores Esc when nothing runs, so a stray Esc at an idle desk cannot cancel your *next* request.

Who can trigger it: Esc twice (every mode, `main.start_stop_keys`), "hey jarvis" while Whisper transcribes (`VoiceStopWatcher`, started by `VoiceLoop`), and "hey jarvis" while the model thinks or he talks (`MicBarge`, which now keeps listening in wake mode during thinking). A spoken "stop" is never sent to the model: `is_stop_phrase` in `VoiceLoop` drops it.

**Exercise 16.** A model call finishes 2 s after you pressed Esc twice. List the three places in the code that make sure its answer is neither spoken nor saved. (Answer: `say()` raises Interrupted via `stopflag.cancelled()`, `SentenceStreamer.feed`, `Brain._ask` check before `save_message`.)

---

## 17. Fix-first part 5: a second way to stop him by voice: `jarvis/wordstop.py`

The wake model stops him only at a score of `INTERRUPT_THRESHOLD` (0.70) because his own voice is in the mic and would otherwise trigger it. But your real "hey jarvis" scores 0.19-0.59 (see `data/wake-triggers.csv`), so it often missed. The backup does not use a score at all: `WordStopWatcher` cuts short phrases out of the mic with the voice detector and asks Whisper what they were. If Whisper writes "stop" (or any word in `STOP_PHRASES`) or "jarvis", he stops.

Three filters keep his own voice from triggering it (explain these in an interview, they are the whole design):
1. **Length:** only 0.2-2.5 s phrases are looked at. His sentences are longer, so they never reach Whisper (cheap too).
2. **Content:** the text must be a stop command or contain "jarvis", in at most 8 words.
3. **Not his own words:** `is_his_own` compares the text with the last 15 words he said (`speaker.played_text()` or Live's `model_text`). "I'm Jarvis" from him is ignored, the same words from you when he is not saying them stop him. Known cost: you cannot stop him with the word "stop" in the 15 words after he says "stop" himself; the wake word and Esc twice still work.

The decision (`decide`) is a pure function, so the tests need no mic or Whisper. Switch it off with `WORD_STOP=0`. The old start-up line "talk over Jarvis to stop him" was wrong in wake mode (only the wake word works), so it now says how to stop him.

**Exercise 17.** Why is the 2.5 s limit on a phrase also a *cost* saving, not only an accuracy rule? (Answer: Whisper is never asked about his long speech, so no GPU time is spent transcribing his own voice.)

---

## 18. Fix-first part 6: reading the screen sharply: `jarvis/screenread.py`, tool `pc_read_screen`
- The live video is 1024 px wide: fine for "which window is open", useless for `-3f(x+3)+3`. A screen QUESTION now gets one still picture at full resolution (cropped to the window in front, long side at most 2560 px, JPEG quality 92), taken in memory and never saved.
- It is an ordinary tool, so it works in the Gemini text path and in Live alike: the tool makes its own Gemini call with the picture and returns plain text. Look only: the module never calls Click, Type or Shortcut (a test greps for that).
- The prompt forces a routine: copy the question and EVERY option exactly, solve, check by putting an endpoint back in, and if the answer matches no option re-read instead of blaming the question. Code enforces it too: no matching option (or "not confident") triggers ONE re-read with two enlarged halves of the picture; if still unsure the tool says "not sure" and the brain must ask you, never guess.
- Bank and password windows are refused (same rule as sight).
- Interview line: "I did not trust the model to be careful, so the code checks its answer against the options it read and makes it look again; unsure becomes a question, not a guess."

## 19. Fix-first part 7: why a look took 6.3 s: `jarvis/tools/pc.py`, `_read_screen`, `_log_step`
- `pc_look` calls the helper's `Snapshot`, which walks the whole accessibility tree of every window (slow on a busy desktop). While a Live conversation watches, Jarvis ALSO asked it for a picture (`use_vision=True`): the helper then takes a screenshot, draws a box and number on every element and sends it back as an image. That extra is the one thing we added in item 3, and it only happens in Live, which is exactly where the 6.3 s was seen. **This is the most likely cause, not a measurement**: the cloud has no Windows desktop, so the real split is for the PC to show.
- Change: `SIGHT_SHOTS` is now off by default (the 1 picture/s stream already shows Gemini the screen), and screen QUESTIONS use `pc_read_screen`, which skips the helper's tree walk completely (the tool takes the picture itself; if the helper is already running it uses its fast `Screenshot` tool, otherwise Pillow in-process, so no helper start-up either).
- To measure instead of guess, each look now prints `[helper made a picture too]` and `[our reading N s]` (time inside Jarvis after the helper answered). Together with `data\pc-steps.csv` (`screen_s` = helper time) that splits the 6.3 s into helper vs us.
- Interview line: "When I could not reproduce a slowdown, I removed the most expensive optional step, added a timer that separates my code from the dependency, and wrote down that the cause was a hypothesis."

## 20. Fix-first part 8: say why Gemini failed, and never fake sight: `jarvis/geminilog.py`, `jarvis/brain.py`, `jarvis/offline.py`
- Before, a failed Gemini call only printed a line in the console, so a silent Jarvis looked broken. Now `geminilog.explain(err)` turns the error into a plain reason (quota used up, servers overloaded, key refused, model name not found, no internet) and Jarvis says ONE sentence: "Gemini isn't working because the free quota is used up for now, so I'm using my offline brain." Every failure (text path, Live, screen reading) also adds a line to `data\gemini-failures.csv` (never committed).
- The offline model is a small 3B model, and small models invent. Two guards: (1) a request about the screen or a click ("solve this", "what's on my screen", "click...") is refused with a fixed sentence BEFORE the model runs; (2) if it still writes "I can see your screen...", that sentence is dropped and replaced by the refusal. It also has no `pc_*` tools at all.
- Interview line: "I do not ask a model to be honest about what it cannot do; I remove the capability and check its output in code."

## A board you can prove: `jarvis/chesspage.py`
- Reading a whole page to rebuild a board failed quietly: an old or cut-off copy still looks like a valid board. Now your Spar page writes one line in its tab title (the board, up to two moves back, an `END` mark) and `_spar` refuses it unless the two moves really lead to that board.
- `parse_move` used to drop a file you named when no piece fitted (`... or moves`). "Rook f1 to d1" then became the a1 rook. Never widen a filter to get an answer.
- Interview line: "I made the source of truth small enough to check, and made every doubt end in no answer."

## Final exercise: the whole trip

On paper, list the nine files above in order and write one sentence for each. Then pick **one** thing you dislike about Jarvis (too eager to wake? too slow to answer?) and find the single constant in `config.py` that controls it. Change it in your scratch branch, run `.\run.ps1 -Mode tests` to be sure nothing broke, and try it by voice.

Answers (open after trying): `LEARN_ANSWERS.md`.
