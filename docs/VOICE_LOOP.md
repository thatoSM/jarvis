# The voice loop: states, transitions, owners

This is the reference for everything that happens between "hey jarvis" and the next "hey jarvis".
The code is `jarvis/voiceloop.py` (the states), `jarvis/main.py` (`reply()`), `jarvis/wake.py` (mic + wake model),
`jarvis/bargein.py` (talking over him), `jarvis/tts.py` (his voice), `jarvis/sounds.py` (ding and hum).
Rule for changing any of it: **change a transition here first, then in `VoiceLoop._enter()`, then add a scenario test.**

## The picture

```
  IDLE --- "hey jarvis" (ding) ---> LISTENING --- you pause ---> THINKING --- a real request ---> REPLYING
   ^                                  ^    ^                        |                              |   |
   |                                  |    +-- bare "hey jarvis" ---+                              |   |
   |                                  |                             |                              |   | you talk over him
   +-- 5 s silence (LISTENING) -------+                             |                              |   | (barge-in): straight to
   +-- nothing heard / end phrase / his echo (from THINKING) -------+                              |   | LISTENING, no ding
   |                                                                                               |   |
   +-- 8 s silence <--- FOLLOWUP <--- reply finished, FOLLOWUP_SECONDS > 0 ------------------------+   |
                         |  ^                                                                          |
                         |  +----------------------------- (LISTENING <---------------------------------+)
                         +-- you speak without the wake word: THINKING
```

Plain list of the arrows:

| From | To | Because |
|---|---|---|
| IDLE | LISTENING | wake word heard (ding plays first) |
| LISTENING | IDLE | you said nothing for 5 s |
| LISTENING / FOLLOWUP | THINKING | you spoke and paused |
| FOLLOWUP | IDLE | 8 s of silence |
| THINKING | IDLE | Whisper heard nothing, or it was an end phrase ("that's all"), or his own echo |
| THINKING | LISTENING | you said just "hey jarvis" inside the window: it is a wake word, not a question (ding, then listen) |
| THINKING | REPLYING | a real request |
| REPLYING | FOLLOWUP | reply finished and `FOLLOWUP_SECONDS` > 0 |
| REPLYING | IDLE | reply failed, or `FOLLOWUP_SECONDS` = 0 |
| REPLYING | LISTENING | barge-in: you talked over him (no ding, no wake word; your first words are kept) |

REPLYING has three sub-phases that are not separate states because they all happen inside one blocking `reply()` call:
**thinking** (hum plays, model is writing), **speaking** (first sentence out, hum stopped), **confirming** (a tool asked yes/no).

## What each transition resets

"Re-armed" = the wake model and the voice detector start from nothing. The mic is only ever read by **one** thing at a time,
except while he speaks in REPLYING, where the barge-in watcher reads it (and lets go during a yes/no, see below).

| Transition | Wake model / mic | Audio buffers | Voice detector (VAD) | Echo level | Timers / sounds | Who owns the mic |
|---|---|---|---|---|---|---|
| start -> IDLE | models loaded; lock taken | empty | fresh | none | none | nobody yet |
| (every wait in) IDLE | `WakeListener.rearm()`: wake model reset, VAD reset, auto-gain reset; a NEW stream is opened so no old audio is replayed | new stream = empty | reset | n/a (watcher not running) | hum stopped (`_enter`) | main thread, wake stream |
| IDLE -> LISTENING | wake stream closed, the ding **starts** (non-blocking) and the stream opens at once, so words right after "hey jarvis" are kept (the voice detector ignores the ding: peak 0.20 on the PC) | `chunks=[]`, or the barge-in prefix | reset at the start of `record_request` | n/a | backchannel counters reset; `wake_at` stamped | main thread, record stream |
| LISTENING -> IDLE | stream closed | dropped | - | - | `prefix`, `wake_at` cleared | nobody |
| LISTENING / FOLLOWUP -> THINKING | stream closed (mic closed while he thinks) | audio goes to Whisper, then dropped | - | - | hum **starts** | nobody |
| THINKING -> IDLE | - | dropped | - | - | hum **stops** | nobody |
| THINKING -> REPLYING | - | - | watcher gets its own VAD, reset | **cleared** (`detector.reset()` in `MicBarge.start`), so one reply's loud echo can't hide you in the next | hum keeps playing until his first sound; watcher thread started; `interrupted`, `captured`, `answer_prefix` cleared | main thread (model, speech queue) + watcher thread (mic) |
| inside REPLYING: first sound | - | - | - | learning starts: mic/speaker loudness per frame while he talks, **your own frames are never learned** | hum fades (60 ms) and stops; `cues.thinking` false | watcher |
| inside REPLYING: hum still on | watcher ignores every frame | cleared | - | reset | - | watcher (ignoring) |
| inside REPLYING: between sentences / nothing playing | - | cleared | - | reset | - | watcher |
| inside REPLYING: a yes/no is asked | watcher keeps listening only while his question is still playing; if you answer over it, it stops him (reply goes on, NOT an interruption) and keeps your words in `answer_prefix`; then it **closes its stream** | - | - | reset | `confirm._asking` true | watcher, then the confirmer alone |
| REPLYING -> FOLLOWUP | watcher stopped and joined (stream closed); all speech finished (`speaker.wait()`) | - | - | - | hum stopped; `FOLLOWUP_SETTLE` (0.4 s) sleep so the room echo dies; backchannel reset; 8 s no-speech timer starts with the recording | main thread, record stream |
| FOLLOWUP -> IDLE | stream closed | dropped | - | - | `prefix`, `wake_at` cleared | nobody; next wait re-arms |
| REPLYING -> LISTENING (barge-in) | watcher sets `interrupted` **first**, then `speaker.interrupt()`: generation bumped, queues drained, `sd.stop()`, hum stopped, `_playing=None`; the model stream raises `Interrupted` | `captured` = only the frames from just before your first voiced frame (not his old echo); becomes the start of the next recording | reset when recording starts | cleared at the next `start()` | history keeps only what you heard | main thread, record stream |
| REPLYING -> IDLE (error) | watcher stopped; hum stopped | - | - | - | - | nobody |

The one place that does the cleanup common to all of these is `VoiceLoop._enter()` (hum off, watcher stopped, backchannel reset,
stale prefix dropped, settle delay). The wake/VAD reset lives in `WakeListener.rearm()` so it cannot be forgotten by a caller.

## Threads

| Thread | Started by | Does | Must never |
|---|---|---|---|
| main | the program | the loop, recording, Whisper, the model, `reply()` | block forever in a state without a way out (Ctrl+C) |
| speaker synth | `Speaker()` | turns queued sentences into audio | start a sentence from before an interrupt (generation check) |
| speaker play | `Speaker()` | plays one sentence at a time (`sd.play` under `_play_lock`) | play two sentences at once |
| barge-in watcher | `MicBarge.start()` in `reply()`, joined in its `finally` | reads the mic while he speaks, decides "that is you" | read the mic while the confirmer does; count the hum, the ding or his echo as you |
| hum | `Cues.start_thinking()` | its own output stream | outlive THINKING |
| avatar server | `--avatar` | reads `speaker.playback_rms()` for the mouth | affect anything else (every failure is one printed line) |

`--voice` (hold F9) is a separate, much simpler loop: wait for the key -> record while held -> Whisper -> `reply()` (no watcher, no hum,
no follow-up window, no wake word). Yes/no questions are answered by holding F9 again. Text mode: `input()`.
All three modes (and `--selftest`) take the same single-instance lock; only silent `--mute` text mode and `--latency` may run beside another Jarvis.

## One instance

`jarvis/runtime.py` holds an exclusive lock on `data/jarvis.lock` (`msvcrt.locking` on Windows, `flock` elsewhere). The operating
system drops the lock when the process ends, even if it crashed or was killed in Task Manager, so a leftover file never blocks a start.
The second copy prints which process holds it and exits.

## Interactions checked in this audit

| Pair | Finding | Status |
|---|---|---|
| wake word x chime | the ding starts and the mic opens at once; speech right after "hey jarvis" is kept. The recorder's voice detector gave the ding+hum a peak of 0.20 on the PC, so it is not mistaken for you. | changed after selftest #2 |
| wake word x quiet mic | your speech peaks near 1000 of 32768; openWakeWord scores quiet speech low. Probable reason for "say it twice". `AutoGain` (`jarvis/gain.py`) lifts quiet audio up to 8x before the model, never touches loud audio. | fixed (mocks); **PC selftest confirms** |
| wake word x follow-up window | the wake model is not listening inside the window, so "hey jarvis" was transcribed as a request and answered ("Yes?"), eating the attempt. Now `strip_wake`: a bare "hey jarvis" is a wake word (ding, listen), and a leading "hey jarvis" is removed from a request. | fixed |
| wake word x re-arm | `wait_for_wake_word` always resets wake model + VAD + gain and opens a fresh stream | verified by test |
| barge-in x follow-up | after a barge-in the loop goes straight to LISTENING with your first words; after a normal reply to FOLLOWUP. Both covered by a replay of your real BARGE_DEBUG frames with follow-ups on. | verified (mocks) |
| barge-in x confirmation | the watcher and the confirmer both read the mic, and an early "yes" cut the question off and was then lost (and the whole reply was marked interrupted). Now an early answer is the answer. | fixed |
| barge-in x hum | the hum is not in `playback_rms()` so the detector had no echo reference during the first-word delay. Watcher now ignores frames while the hum plays. | fixed |
| barge-in x his old echo | `captured` held 1.3 s of audio, mostly his echo, which Whisper wrote into your next request. Now trimmed to just before your first voiced frame. | fixed |
| barge-in x default | was **off** unless `-BargeIn` was given. Now on by default (`-NoBargeIn` / `BARGE_IN_DEFAULT=0` turns it off). | changed |
| backchannel x barge-in | backchannel plays only while *you* talk (mic closed to him), never in a confirmation; its sound is muted from the recorder's VAD. | ok |
| F9 x everything | F9 mode has none of the wake/barge/follow-up machinery; it shares only `reply()` and the lock. | ok |
| avatar x speaker | mouth reads `playback_rms()`, which is zero between sentences and after `interrupt()`, so the mouth closes when he is cut off. Avatar failure never reaches the loop. | verified (mocks) |
| Piper x Kokoro | both go through `Speaker`; Kokoro falls back to Piper with a warning. Engine only changes the voice. | ok |
| Gemini x Ollama | fallback happens only if the first backend failed **before** he said anything. After the first spoken sentence a failure now stops with a message instead of starting the answer over in a second voice. | fixed |
| confirmations x memory | a turn that asked yes/no is saved with `action=1` and skipped on restore (no replayed "open notepad"). | ok (existing tests) |
| memory x barge-in | an interrupted reply is stored as only what you heard; the backend's in-memory history is reloaded. | ok |
| startup noise | one place (`runtime.quiet_startup`, run when the package is imported) hides the known HF_TOKEN / torch dropout / weight_norm / jit warnings and sets the HF/ORT/tokenizer env vars. Real errors and other warnings still print. | fixed |

## What is only proven by mocks, and what only your PC can prove

- Mocks (run in CI): state order, resets, no two sentences at once, the detector firing on your real frames, hum/ding handling,
  confirmation answers, lock behaviour with real processes, warning filters, fallback rules.
- Only your PC: whether `AutoGain` really fixes "say it twice" on your mic, whether barge-in fires on your room and speakers,
  how the ding and hum sound on your mic, the avatar. `.\run.ps1 -Mode selftest` checks each and writes the numbers to a log.
