# Jarvis roadmap (parts 1-23 of Thato's brief)

Status: `todo`, `doing`, `done (PR #)`. Each PR updates this file, so work can continue in a new session if usage runs out.
Rules: free tools only, never enable billing, ask before downloads over 500 MB, one PR per part, tests with each, never `git add .`, never commit voice/screenshots/logs.

## Fix first
| # | Part | Status |
|---|------|--------|
| 1 | v1beta fixed in code for Live (live.py, doctor.py), pinned google-genai, doctor tells wrong API version from missing model, 503 fallback tested (FAIL only if both fail) | done (PR #56) |
| 2 | Enrol: measure noise BEFORE "Speak now!", same auto-gain as live, level bar | done (PR #57) |
| 3 | live.py: run tools as a separate task so speech/cancel is handled at once | todo (other thread) |
| 4 | Stop (Esc x2, "Hey Jarvis, stop") cancels Whisper, Gemini text and Ollama paths too | todo (other thread) |
| 5 | Whisper "jarvis"/"stop" backup for interrupts; fix startup line | done (PR #66) |
| 6 | Screen questions: sharp screenshot first, read back options, no guessing, text path too | done (PR #65) |
| 7 | Speed: why pc_look took 6.3 s; fast Screenshot tool for screen questions | done (PR #67) |
| 8 | Gemini failure: say why in one sentence + log; offline model never claims to see the screen | done (PR #68) |
| 9 | Code on disk newer than running Jarvis: tell and offer restart | done (PR #59) |
| 10 | Hide windows-mcp console; restart helper once if it dies | done (PR #61) |
| 11 | LIVE_VOICE in .env + command that plays voice samples | done (PR #63) |

**STOP adding features after 11 until Thato confirms Live, screen reading and both stop methods on the PC.**

## A. Finish the basics
12 Hearing fixes (short "yes" dropped, near-miss wakes, misheard names, repeated "Hey Jarvis") - todo
13 Trick text is never instructions; payments/banking/passwords: stop - todo

## B. Everyday use
14 Action history + undo - todo | 15 Routines - todo | 16 Memory review/correct/delete - todo | 17 Upkeep + one update command - todo

## C. Improvement loop
18 Mistake log (off by default) - todo | 19 "Fix that" -> test case - todo | 20 Recording mode (20% test only) - todo
21 Kaggle: custom wake model, Whisper small fine-tune - todo | 22 Adopt new model only if better and fits 6 GB - todo | 23 Local command model (check licences) - todo

Then: only fix bugs and benchmark failures.

## Low-usage queue (Thato, 8 PRs in order, one thread, merge on green)
| PR | Group | Status |
|----|-------|--------|
| 1 | Protect my files (no typing into open documents, no .env/key/password files, no Enter unless asked) | done (PR #70) |
| 6a | Crash fix first: one shared tk thread (jarvis/tkhost.py) for sign/overlay/captions, 'Sorry, I restarted' after a crash | done (PR #71) |
| 2 (merged #72) | Hear me: Live follow-up countdown starts at playback end, restarts on local speech, 30 s idle, "that's all" closes (test with 20 s answer); `run.ps1 -Mode mic` picks the best microphone; clips under 1 s of speech are not judged by the voice lock (confirm yes/no still is); speaker-scores.csv gets peak + clipped_pct. NOT done / safer choice: Windows input volume is never changed by Jarvis (only advised); the wake-score cause (0.03-0.20) is not proven: run `-Mode mic` and send data\wake-triggers.csv + speaker-scores.csv; Whisper stop backup (wordstop) covering wakes under 0.70 is NOT TESTED on the PC | doing |
| 3 | Subtitles: Live input/output transcripts feed the bar (his words wait for the voice using audio length), cleared on stop/interrupt | done (PR #73; real bar timing NOT TESTED on PC) |
| 4 | Speed, yes/no by risk, thinking: jarvis/localcmd.py (time, timer, volume, scroll, stop, open app/site: no model, Whisper/text path only; Live still uses its model); only needed tools per request + thinking_level minimal/high (jarvis/thinking.py); first 503 goes straight to flash-lite (GEMINI_RETRIES=0); open_app never asks; banking/payment/sign-in windows stop PC actions; "On it" for multi-step. Safer choice: Live has no per-task thinking setting, so hard tasks are not re-routed to the text model (NOT done). Real latency NOT measured on the PC | done (PR #74) |
| 5 | Screen questions: already built in PR #65; PR #75 added high thinking for the read. Real-screen accuracy NOT TESTED on the PC | done (PR #75) |
| 6 | Self-recovery + tray: tray "Update Jarvis" (pull, pip if needed, restart, confirm running, roll back on failure; refuses with local changes); mic falls back once to the Windows default; picture-changed counts as VERIFIED (Calculator digits are not in the element list); README "Everyday use". Live now runs simple commands locally (jarvis/localcmd) once the transcript settles (LIVE_LOCAL_SETTLE 0.5 s), drops Gemini's own answer and tool calls for that turn, logs data/live-local.csv; maths-type questions go to the text model (high thinking) and are spoken with the LOCAL voice (not Live's: sending text into Live is untested). NOT done: reopening a crashed app, finding a moved button, second route with more thinking. Log fixes (Thato's PC log): screen questions in pc_look are redirected to pc_read_screen (helper never started); helper is started as uv's own python.exe (`-m windows_mcp serve`, no uv/launcher, CREATE_NO_WINDOW) with the old uv start as fallback, NOT tested with Windows Terminal as default; own windows (Jarvis, helper) are skipped when choosing the window to capture (the helper's own process tree is not yet known to it); Live says "Still working on it." after 5 s and gives up at 25 s (text path NOT done); screen read thinks `low` unless the question is maths-like or on the re-read. Reading the answer as soon as the first sentence is ready is NOT done (the reader returns JSON). All NOT TESTED on the PC; the under-1-s target is not measured yet | done (this PR) |
| 7 | `run.ps1 -Mode checkall` (jarvis/checkall.py) writes data/CHECK.md with PASS / FAIL / NOT TESTED + reason for mic (plays a tone first and checks the mic hears it: nothing heard is never a PASS), wake, Live (Piper speech fed in: hears, answers, follow-up, stop), subtitles, screen reading, PC control. logs/jarvis.log (rotating 1 MB x3, keys and passwords hidden, jarvis/logtee.py). The tray runs checkall after an Update, only when the PC has been idle. NOT TESTED on the PC; a real spoken stop and Esc twice stay NOT TESTED by design | done (this PR) |
| 8 | pcbench: unique text per run, new empty Notepad tab, refuses to start with Notepad windows/saved tabs open, deletes only its own saved-tab files, yes/no counts updated for PR 4, `-Brain live` (jarvis/pcbench/livebrain.py). 44/60 cause is a HYPOTHESIS (stale Notepad text + yes/no counts); 90% target NOT measured; -Brain live NOT run | done (this PR) |
Then STOP; one PowerShell block + 5-line summary + "close your documents before tests".
