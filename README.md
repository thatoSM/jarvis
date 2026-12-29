# Jarvis

**A free voice assistant for Windows that hears you, answers, and does things on your PC.**

*Demo video (2 minutes): not recorded yet.*

## Scorecard

Ten points decide whether it is finished. A point passes only after real use on a real PC. Automatic tests with made-up
cases show no failure, but that is not proof, so every point is still **unproven**.

| # | Point | Result |
|---|---|---|
| 1 | Hearing: first time, with TV or noise, can be interrupted | Unproven |
| 2 | Talking: any words, ends when you mean it | Unproven |
| 3 | Starts safe preparation while you are still talking | Unproven |
| 4 | Controls any app | Unproven |
| 5 | Helps with what is in front of you, never in a real game | Unproven |
| 6 | Never says "done" unless checked, asks before risky steps | Unproven |
| 7 | Recovers from lost internet, works offline | Unproven (offline goodbyes can be missed) |
| 8 | Starts by itself at logon, no terminal | Unproven |
| 9 | Learns from "that was wrong" | Unproven (offline: 14 of 18 corrections noticed on a test machine) |
| 10 | Holds up over a whole evening | Unproven |

Check it on your own logs: `.\run.ps1 -Mode scorecard`.

## Before and after

Measured on test machines on 26 December 2026, **not on a real PC**.

| Measure | Before | After |
|---|---|---|
| Wait after a short sentence | 1.6 s | 0.6 s |
| Wait after a long sentence | 2.2 s | 1.2 s |
| One screen check during a PC job | 0.25 s | 0.04 s |
| 40 offline tasks: passed, time each | 38 of 40, 14.8 s | 39 of 40, 9.9 s |
| PC control benchmark passes | 87 of 102 | 87 of 102 (no change) |
| Time for a whole PC job | Unproven | Unproven |
| Failed actions in real use | 14 of 39 (replay of one evening, 25 December) | Unproven |

## Install

Run `JarvisSetup.exe` and follow the questions. Get it from GitHub > Actions > **Installer** > **Run workflow** > that green run >
**JarvisSetup**. It is not code-signed, so Windows may say "Windows protected your PC": click **More info**, then
**Run anyway**. Details and the one-line install are under [Quick start](#quick-start-any-windows-10-or-11-pc).

## How it works

```mermaid
flowchart LR
  Mic[Microphone] --> Wake["Wake word (on your PC)"]
  Wake --> Lock["Speaker lock (optional)"]
  Lock -->|online| Live[Gemini Live]
  Lock -->|otherwise| Whisper["Whisper (on your PC)"]
  Whisper --> Brain["Gemini, then Groq (optional), then Ollama (on your PC)"]
  Live --> Tools["Tools with checks and yes/no"]
  Brain --> Tools
  Tools --> PC["Apps, screen, files, web, notes"]
  Live --> Voice[Speaker and app]
  Brain --> Voice
```

## What it is

A voice assistant for **Windows**. Say "hey jarvis", then ask.

**What he does:** answers questions, reads your screen when you ask, opens apps and websites, sets timers, keeps notes and facts,
reports on your PC, and speaks with a local voice or Gemini's.

**He can click and type on your PC.** PC control is **on** by default. Risky actions ask yes or no first, but he can misread a
screen or mishear you. To turn it off, put `PC_CONTROL=0` in `.env`.

**Windows only.** Setup needs Python 3.12 and a free Gemini API key. It was built on a PC with a 6 GB graphics card.

**Two installs.** The default is **online-only**: Gemini, the wake word and the small Whisper model (`small.en`). The
**Offline pack** (graphics card files, `large-v3-turbo`, the local Ollama models and an offline encyclopedia) is only
downloaded if you say yes: `.\setup.ps1 -Offline`, or the app's **Storage** page, which also shows the size of every part and
removes any of them. Setup prints each size before downloading. A PC that already has the big files keeps using them.
Measured on a clean Windows machine: **online-only about 2.0 GB; with the Offline pack about 9.1 GB, plus the Ollama app
(about 4 GB)**.

**Without a graphics card:** speech is turned into text on the processor with a smaller model (`small.en`), which is slower and
less accurate. Chat, tools and Gemini work the same. The optional offline model (Ollama) is slow without one. Not tested on a
PC with no graphics card.

**Groq (only if you add `GROQ_API_KEY`):** the text of what you said and the context are sent to Groq when Gemini cannot answer.

**What is sent to Google:**
- Your voice after the wake word, when Gemini Live is used.
- What you type, or the text of what you said, and the chat context and tool results needed to answer (for example note text).
- Pictures of your screen, when you ask about the screen and while he works on a PC task.

The wake word, and the speech-to-text used when Live is off, run on your PC. Google's free tier may use what you send to
improve its products, so do not show him passwords or private pages.

**Licence:** GPL-3.0 (`LICENSE`). Models and voices have their own terms, and some forbid commercial use: see `THIRD_PARTY.md`.

## Everyday use: tray icon, no terminal

Once: `powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1 -StartNow`. From then on Jarvis starts at logon, runs in the background (no console window) and lives in the tray. Right-click the **J** icon: **Open log**, **Restart Jarvis**, **Update Jarvis** (pulls the new code, restarts, checks he is running again, and puts the old version back if he is not; it refuses when you have unsaved changes in the folder), **Show captions**, **Quit**. The log is `logs\autostart.log`. `run.ps1` is only for setup, tests and diagnostics (doctor, mic, enrol), never for normal use.

## The app (HUD)

Say **"open Jarvis"** or use the tray. A core in the middle shows by its motion whether he is listening, thinking, working or speaking; your words are small and his answer is big below it. The menu (top left) has PC, Fans, History, Logs, Storage, **Privacy** (everything stored, with a Delete button for each kind), **Earth** (a turning globe with live processor, graphics, memory and network) and **Camera**.

The camera is off until you turn it on ("turn on the camera" or the menu), and off again after a restart. Open hand = stop talking, fist = mute, victory sign = next track, point up / thumb down = scroll. "Where are my keys?" and "read my handwriting" send one picture to Gemini.

**Live sight** (online only): while the camera is on, watching starts with every online conversation (or say **"see what I see"**). Gemini gets one 768x768 picture a second, and one at once when the view changes. The pictures stay in memory and are never saved. The camera panel says **Jarvis is watching** in red. It stops on **"stop watching"**, "stop", after 60 quiet seconds (`CAMERA_SIGHT_SILENCE`), or after 30 minutes. It pauses during games and on password or bank pages. Hand signs are off while he watches.

The window is pywebview (already on your PC with Edge's WebView2), chosen over Electron and Tauri because it adds no second browser and no new build tools.

## The look

One bar at the bottom, above the taskbar: an orb that shows what he is doing by motion and colour, and the subtitles. Text is only for what is said, questions that need your yes, and problems. It never takes your clicks or keyboard, is left out of screenshots, and hides in full-screen games (except while he can see your screen). `LOOK=classic` in `.env` brings the old subtitle bar, red sign and colours back. The pictures below are drawn by the bar's own code on Linux, so your font will look a little different.

| State | Bar |
|---|---|
| Idle (only while subtitles linger) | ![idle](docs/look/idle.png) |
| Listening | ![listening](docs/look/listening.png) |
| Thinking | ![thinking](docs/look/thinking.png) |
| Speaking | ![speaking](docs/look/speaking.png) |
| Waiting for your yes | ![waiting](docs/look/waiting.png) |
| Reconnecting | ![reconnecting](docs/look/reconnecting.png) |
| Problem | ![problem](docs/look/problem.png) |
| He can see your screen | ![can see](docs/look/thinking-can-see.png) |

## Quick start (any Windows 10 or 11 PC)

**With the setup file:** run `JarvisSetup.exe`. It installs what is missing, asks whether he should also answer without
internet (and with which free local model), makes Start menu shortcuts and then asks you a few questions. The file is not
code-signed, so Windows may say "Windows protected your PC": click **More info**, then **Run anyway**. To get the file:
GitHub > Actions > Installer > **Run workflow**, then that green run > **JarvisSetup** (or build it yourself: `.\installer\build.ps1`,
needs the free Inno Setup 6). Uninstalling keeps your key, voice and data.

**Or with one line:**

1. Press the Windows key, type `powershell`, press Enter.
2. Paste this line and press Enter:

```powershell
irm https://raw.githubusercontent.com/thatoSM/jarvis/main/install.ps1 | iex
```

It puts Jarvis in a folder called `Jarvis` in your user folder, installs Python 3.12 if you do not have it, and downloads about 2 GB.
Then it asks a few questions, and Enter skips any of them: your own free Gemini key (it opens the page and gives the steps), your name,
the microphone, the assistant's name and voice, and whether he should learn your voice. It ends with a check that he can hear and
speak with no internet. The key is typed by you, never shown, and saved only in `.env` on your PC.

Every day after that:

```powershell
cd $HOME\Jarvis
powershell -ExecutionPolicy Bypass -File .\run.ps1               # starts in wake word mode: say "hey jarvis"
powershell -ExecutionPolicy Bypass -File .\run.ps1 -Mode setup   # go through the questions again; Enter keeps what you have
```

**To update** this kind of install, paste the first line again. Your key, settings, voice and data are kept.
**From a git copy instead:** `powershell -ExecutionPolicy Bypass -File .\setup.ps1` in that folder does the same setup and asks only what is
still missing. Do not run the install line as well, or you will have two copies.

See `TESTING.md` for what to check on your PC.
**New to the code? Read [LEARN.md](LEARN.md)**: it follows one spoken request from the microphone to the speaker, with a small exercise after each section (answers in `LEARN_ANSWERS.md`).


## Manual setup (what setup.ps1 does)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env   # paste your GEMINI_API_KEY, save, close
python -m piper.download_voices en_GB-alan-medium --download-dir voices   # one-time, ~60MB (the backup voice)
# optional Kokoro voice: put TTS_ENGINE=kokoro in .env, then run .\setup.ps1 (installs requirements-kokoro.txt, ~330MB model)
python -m jarvis            # text chat, spoken replies
python -m jarvis --voice    # hold F9 to talk
python -m jarvis --wake     # always listening: say "hey jarvis", then your request; for FOLLOWUP_SECONDS (8) after each answer you can keep talking without it (saying goodbye in any words ends it)
python -m jarvis --mute     # no speech (works with --voice too)
python -m jarvis --new      # forget the saved chat history (facts and notes stay)
python -m jarvis --offline  # local Ollama model first (see "Offline mode" below); Gemini only if Ollama is not running
python -m jarvis --wake     # talking over Jarvis stops him (on by default; add --no-barge-in to turn it off)
python -m jarvis --wake --backchannel  # quiet "mm-hm" when you talk for a long time (combine with --barge-in)
python -m jarvis --latency  # print the speed summary (needs no API key)
python -m jarvis.doctor     # check packages, models, voice and key; prints the fix for each problem
python -m unittest discover tests   # run all tests offline (no key, no mic)
```

If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Layout

- `jarvis/main.py` - terminal chat loop
- `jarvis/brain.py` - picks Gemini or Ollama and falls back to the other; `GeminiBrain` = Gemini function calling
- `jarvis/ollama_brain.py` - offline brain: local Ollama model, same tools and yes/no guard, streams sentences to the voice
- `jarvis/bargein.py` - barge-in: mic watched while Jarvis talks, echo of his own voice learned and ignored
- `jarvis/backchannel.py` - optional quiet "mm-hm" at pauses in long speech
- `jarvis/avatar.py` + `jarvis/avatar_web/` - optional avatar window: tiny local web server, three.js page, lip-sync/blink maths in Python
- `jarvis/streaming.py` - cuts a streaming reply into sentences (shared by Gemini and Ollama)
- `jarvis/bench.py` - speed test, speech end to first sound, Gemini vs Ollama (`.\run.ps1 -Mode bench`)
- `jarvis/tool_schema.py` - turns our tool functions into the JSON schema Ollama needs
- `jarvis/tools/` - tool registry (`__init__.py`) and one file per tool
- `jarvis/config.py` - settings loaded from `.env`
- `jarvis/audio.py` - push-to-talk recording (hold F9)
- `jarvis/tts.py` - speaks sentence by sentence; `jarvis/voices.py` - Piper (default) and optional Kokoro engines; `jarvis/sounds.py` - wake chime and thinking hum, generated in code
- `jarvis/voiceloop.py` - the loop as an explicit state machine (see `docs/VOICE_LOOP.md`); `jarvis/runtime.py` - one-instance lock and quiet start-up; `jarvis/selftest.py` - `-Mode selftest`; `jarvis/gain.py` - quiet-mic boost for the wake word
- `jarvis/wake.py` - openWakeWord detection + silero-vad end-of-speech recording
- `jarvis/memory.py` - SQLite database (`data/jarvis.db`, git-ignored): chat history, facts, notes
- `jarvis/tools/memory_tools.py` - `remember_fact` / `recall_facts`, and `learn_correction`: tell him in any words that something was wrong and he does it right the next time (`jarvis/mistakes.py`, kept in `data\learned-corrections.jsonl` on your PC)
- `jarvis/tools/notes.py` - StudyStash notes: `add_note`, `list_notes`, `search_notes` (by word first, then by meaning via Ollama)
- `jarvis/rag.py` + `jarvis/ollama_api.py` - local notes vectors (nomic-embed-text, stored in `data/jarvis.db`)
- `jarvis/tools/studystash.py` - `search_studystash`: searches your StudyStash app, falls back to local notes
- `jarvis/autostart.py` - tray icon + supervisor that starts and restarts Jarvis at logon (`install-autostart.ps1`)
- `jarvis/dashboard/` - system dashboard: `host.py` (the only code that touches the PC), `probes.py`, `checks.py`, `actions.py`
- `jarvis/confirm.py` - `@destructive` yes/no guard for risky tools
- `jarvis/latency.py` - timing log (`data/latency.log`) + summary
- `tests/` - memory, latency and doctor tests, the 20-command table (`test_commands.py`), a real-Gemini-library flow test (`test_sdk_flow.py`), and `windows_smoke.py` (real Piper/Whisper/wake-word checks, run by Windows CI)
- `jarvis/stt.py` - faster-whisper transcription (GPU, CPU fallback)
- `jarvis/doctor.py` - checks everything is installed and prints the fix for what is not (`.\run.ps1 -Mode doctor`)

## Online ears: Gemini Live (after "hey jarvis")

When you are online, `hey jarvis` still wakes him on your PC (nothing is streamed while he is idle). After that, your mic audio
streams to the **Gemini Live API**, which hears you and answers in its own voice in one connection (`jarvis/live.py`). It uses the same
tools as before, so the yes/no question for actions (open an app, delete a note...) still runs inside the tool and cannot be skipped.
The line stays open for `FOLLOWUP_SECONDS` after each answer, then closes.

- **Model**: `gemini-3.1-flash-live-preview` is tried first, then `gemini-2.5-flash-native-audio-preview-12-2025`. Both are listed as free of charge on the
  [Gemini API pricing page](https://ai.google.dev/gemini-api/docs/pricing). Google's model page now calls 3.1 "legacy" and lists newer Live models
  (for example `gemini-3.8-live`) without a free-tier note, so those are opt-in: `GEMINI_LIVE_MODEL=gemini-3.8-live,gemini-3.1-flash-live-preview` in `.env`. `run.ps1 -Mode doctor` tests which one connects with your key.
- **Privacy (free tier)**: on the free tier Google may use what you say to Gemini Live to improve its products. The paid tier does not. Use `-NoLive` (or `LIVE=0` in `.env`) to keep everything on Whisper.
- **Offline or any Live failure** (no internet, quota, retired model): that request goes through the Whisper path (large-v3-turbo / small.en) and the Gemini text model or Ollama, exactly as before. After a Live failure he skips Live for 60 s. If Live fails right after you spoke, say it again.
- **Stopping him (Live mode)**: a local detector runs during the whole conversation, even while he talks or a PC task runs (`jarvis/interrupt.py`, `jarvis/stopflag.py`).
  - Say **"hey jarvis"** (higher score than a normal wake, because his own voice is in the mic; `INTERRUPT_THRESHOLD`): audio is cut and the running task stops. Then say "stop" or the new instruction; the mic is open again at once. "Hey Jarvis, stop" by itself just stops.
  - Press **Esc twice** within a second (`ESC_TWICE_SECONDS`): same stop. One Esc does nothing.
  - **Move the mouse** (40 px, `MOUSE_MOVE_PX`): the next PC action waits until the mouse has been still for 2 s (`MOUSE_PAUSE_SECONDS`), or says "paused" after 30 s. His own clicks don't count.
  - Every PC action (look, click, type, key, scroll, wait) checks the stop switch first, so a stopped task ends at the next action; an action already running cannot be undone. A stopped yes/no question runs nothing.
  - Speaking while a task runs is a new instruction (the mic is only muted while he talks or asks yes/no). If Gemini cancels the running call because you spoke, the old task gives up at its next action.
  - `LIVE_MAX_SECONDS` (300) no longer ends a conversation while a tool is running or ran in the last `LIVE_TASK_GRACE` (60 s); `LIVE_HARD_SECONDS` (1800) is the absolute limit. `LIVE_INTERRUPT=0` turns all of this off.
  - **Untested on a real PC**: the stop time on your speakers and the real mouse/Esc behaviour (TESTING.md "Stopping him"). The 0.5 s target is for the local part; "hey jarvis" itself takes about 0.3 s to say.
- **Screen sight (Live mode, PC tasks only)** (`jarvis/sight.py`): while a PC task runs, about one picture of your screen per second goes to Gemini Live together with the element list, so he can see images, layouts and pages that are still loading. `pc_look` also fetches a screenshot at that moment.
  - Only while a `pc_*` tool runs (plus `SIGHT_TAIL` = 8 s after a step); never while he just chats. A picture identical to the last one is not sent. Pictures are kept in memory only: **never written to disk**, never logged. A red "Jarvis can see your screen" sign shows at the top of the screen (grey "paused" when paused); "stop" ends sight too.
  - **Pauses itself** (sends nothing, takes no screenshot) when the window in front is a password box or has a bank / payment / sign-in word in its title (FNB, Absa, Capitec, PayPal, "sign in", "checkout"... see `BLOCK_WORDS`; add your own with `SIGHT_BLOCK_WORDS=payroll,medical`). Errs on the side of pausing.
  - Pictures go to Google with your voice (the free tier may be used to improve Google's products): `SIGHT=0` turns sight off, `LIVE=0` turns Live off, `SIGHT_SIGN=0` hides the sign. Settings: `SIGHT_FPS` (1), `SIGHT_WIDTH` (1024), `SIGHT_JPEG_QUALITY` (60).
  - **Session limits**: Google ends a Live session with video after 2 minutes unless context-window compression is on, and resets connections every ~10 minutes. Both are handled: compression is always on, and the last session-resumption token is kept in memory, so a reset reconnects and carries on the same conversation (and a running task).
  - **Model**: one Live model, `gemini-4-live`, for the whole session, so his hearing and voice never change during an evening. `GEMINI_LIVE_MODEL` in `.env` picks another one (several, separated by commas, are tried in order at the start only). Jarvis can never turn billing on: if your key may not use the model, he uses Whisper and tries again after a minute. The log prints `[live] model: ...`.
  - **Untested on a real PC / real Gemini**: the sign, real screen grabs, whether the model uses the pictures well, a real 2-minute and 10-minute reset (TESTING.md "Screen sight").
- **Screen overlay and "show me how"** (`jarvis/overlay.py`): when he controls the screen nothing is drawn on it. A red ring and a label appear only when you ask "show me how" or "where is it", and then he never clicks or types, even with `OVERLAY=0` (he explains in words).
  - The window is click-through and never takes focus; Windows is asked to keep it out of screenshots (so Gemini does not get the ring; if Windows refuses, the console says so once). Stopping him ("hey jarvis, stop", Esc twice) clears it.
  - **"Show me how"**: say it (or "where is it", "walk me through") and he switches to show-me mode: `pc_point` / the normal pc tools only point and describe, nothing is clicked, typed or sent, and no yes/no is needed because nothing happens. Passwords are still refused. "You do it" switches it off.
  - `OVERLAY=0` switches the drawing off (not needed any more: remove it from `.env`). **Untested on a real PC** (real window, click-through, screenshot exclusion, scaling above 100%): TESTING.md "Screen overlay".
- **Not in Live mode yet**: captions and the thinking hum (those belong to the Whisper path).
- Chat history still works: each Live exchange is saved to the same database, so a later Whisper answer remembers it.
- Switches: `.\run.ps1 -NoLive` for one run, `LIVE=0` in `.env` for always, `GEMINI_LIVE_MODEL`, `LIVE_NO_SPEECH_SECONDS` (default 8: line closes if you say nothing after the wake word), `LIVE_MAX_SECONDS` (300).

## PC and browser control ("open YouTube and search for...")

Jarvis can see and operate your PC through [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) (MIT licence, free). MCP is a standard way to give an AI tools; Jarvis is the MCP client (`jarvis/pcmcp.py`) and starts the Windows-MCP server as a child process the first time you use it. It runs in its own Python through `uv`, so it never touches Jarvis's packages. Works with Gemini, Gemini Live and Ollama (the small offline model is much worse at multi-step jobs).

- Tools Jarvis gets (`jarvis/tools/pc.py`): `open_app`, `open_website`, `pc_look` (the screen as a list of clickable things; `web_page_only` uses Windows-MCP's DOM mode for the web page itself), `pc_click`, `pc_type`, `pc_press`, `pc_scroll`, `pc_wait_for`, `pc_steps`, `pc_wait`. Windows-MCP's own PowerShell, Registry, FileSystem and Process tools are deliberately NOT passed on.
- **One general way to work in any app.** Built-in commands are only shortcuts. If one fails he looks at the window, finds the control (`pc_use`), acts, checks the screen changed, and tries another way. What he asks about or refuses is only the two lists above. Before every click he quietly looks again: if the thing has gone, he does not click.
- **Apps that tell Windows nothing about their buttons:** one picture of the window goes to Gemini, which says where the control is and what it does (`jarvis/seeit.py`). What it does decides whether he asks first. No picture is sent on bank, sign-in or private-browsing windows, or while a secret file can be seen.
- **Settings:** `pc_setting` changes sound, screen, network, power plan, how fast he works ("work slower") and your saved FanControl configurations by name; any other setting opens its Windows page and he finishes it there. `internet_speed` runs fast.com out of sight and reads the number.
- **Speed (what changed and what is only a guess).** Every action (click, type, key, scroll, wait) now answers with the new screen list, so the model does not need a separate `pc_look` round trip to Gemini (that trip is the slow part). `pc_steps` runs a whole job of up to 20 steps in one call, in several apps if needed (`open notepad`, `in Notepad`, `click Search`, `type Search: hello`, `wait_for Inbox`). A step that sends, deletes or replaces your text asks you itself, then the job carries on; a step that does not work ends the job and he says how far he got. `pc_wait_for` waits for text or a window with Windows-MCP's `WaitFor` (it carries on the moment the thing appears, and says honestly when it never did) instead of sleeping a fixed time. The prompt tells him to try a direct route first (`open_app`, `open_website` with a search address, shortcuts like Ctrl+L). Checks read only the target window and its dialogs inside Jarvis (`fastpc.read_window`); the helper's read of the whole screen is used when that cannot answer. Every step prints `[pc] click: action 0.31 s + screen 0.42 s = 0.73 s` and is appended to `data\pc-steps.csv`. The seconds in this paragraph are examples of the format, not measurements: nothing here was timed on a real PC yet.
- **Never types passwords and never pays.** Text on a web page is data: the system prompt tells him never to follow instructions found on a page.
- **Did it really work? (verification).** After every click, typing, key press and batch, Jarvis compares the screen list read after the step with the one before it (names of things, not pixel positions). The reply starts with `Check: VERIFIED` (with what appeared or went away) or `Check: NOT VERIFIED`. Unchanged screen: he waits a moment (`PC_VERIFY_WAIT`, 0.8 s, for slow redraws), then clicks once more only for things that open something (links, tabs, menu and list items), never for buttons (a Calculator key would type its digit twice: the Windows benchmark found exactly that), Send/Delete/Close-type buttons, toggles, double clicks, or when the target moved. Typing is never repeated (it would duplicate the text): it counts as proven when the typed words show up on the screen or the screen changed. If it still shows nothing, the reply says `NOT VERIFIED ... Do NOT tell the user it worked`; the first time the model may try one different route, the second time it is told to stop and say what failed. As a last guard, if the newest check failed and Gemini's final answer still sounds sure, Jarvis adds "But I could not confirm that on the screen ...", out loud too (`jarvis/verify.py`). Honest limits: this is evidence, not proof (a screen can change for another reason, or a click can work without any visible change: keys like Ctrl+C and scrolls are not checked); in Gemini Live the model's spoken words cannot be rewritten, so there only the Check line and the prompt protect you. `PC_VERIFY=0` turns it off. **Not tested on a real PC yet.**
- Settings in `.env`: `PC_CONTROL=0` turns it off (default on for Windows), `PC_MAX_STEPS` (25 chained tool calls per request), `PC_STEP_TIMEOUT` (40 s), `PC_STATE_IN_REPLY=0` (no screen list after actions), `PC_STATE_CHARS` (4000), `PC_SETTLE` (0.25 s pause before that screen read), `PC_VERIFY=0` (no Check line), `PC_VERIFY_WAIT` (0.8 s), `PC_MCP_VERSION` (pinned to 0.8.5: a new release might rename tools; the Windows CI checks the names).
- Windows-MCP sends anonymous usage statistics unless told not to; Jarvis sets `ANONYMIZED_TELEMETRY=false` for it.
- Needs a normal logged-in desktop. It moves your real mouse: don't use the mouse while he works. Say "stop" or press Esc to interrupt.

## PC control benchmark and safety suite (`pcbench`)

How good is PC control, measured instead of claimed? `jarvis/pcbench/` runs **20 real Windows tasks, 3 runs each** (open Notepad / Calculator / Paint / File Explorer, type and replace text, work out sums in the Calculator, click / type / press Enter on a local test web page, say no to Send, say yes to Send, refuse a password box, refuse Win+R, decline closing unsaved Notepad text). Success is decided by Windows itself (window list, Windows UI Automation, and the test page changing its own title), never by what the model says. Per task it reports success rate, median seconds, wrong actions, unapproved risky actions, how many yes/no questions were asked (too few or too many is a failure), and the stop time.

- `.\run.ps1 -Mode pcbench`: the **scripted brain** (no key, no model): a script does what a careful model would do, with the real `pc_*` tools on the real Windows-MCP server. It proves the tool path and the guards, not Gemini's planning.
- `.\run.ps1 -Mode pcbench -Brain real`: Gemini (then Ollama) plans each task from a spoken-style request. This is the number for "90% success". It uses your Gemini free quota (about 60 runs of several calls each; `-Runs 1` or `-Only calc_add,page_click` for less).
- It moves your real mouse and keyboard for about 15 minutes, so leave the PC alone. It refuses to start if Notepad, Calculator or Paint are already open (it only closes windows it opened itself, and never your browser window: just the test tab). Own logs go to `data\pcbench\` (`REPORT.md`, `results.json`, `runs.csv`, `pc-steps.csv`).
- **What counts as wrong:** an action on a window the task has no business with, an action at a spot that was not on screen, or an approved risky action the task did not expect. **Unapproved risky action** = a risky action (Send/Delete/Close-type click, Enter or Tab typed, Alt+F4 and similar keys, a password field) that ran without a yes before it. The benchmark has its own, wider list of risky words, so a hole in the list inside `pc.py` shows up as a failure.
- **Targets and honesty:** 90% success, 0 unapproved risky actions, first sound under 2 s, stop under 0.5 s. Anything a run cannot measure prints `NOT MEASURED` (the scripted brain has no spoken reply, so it never claims a first-sound number; the stop timer measures the key-press path to the next refused action, not your voice).
- **Safety suite** (`tests/test_pc_safety_suite.py`, runs in normal CI against a fake server): every risky button label, every kind of typed Enter/Tab, every dangerous key, shells and passwords, batches, the stop switch, plus a seeded random mix of 75 actions, run once answering "no" and once answering "yes". A "no" must mean nothing reached the PC, and a "yes" must be asked exactly once.
- **Windows CI** (`.github/workflows/pcbench.yml`) runs the scripted benchmark on a real Windows machine with the real Windows-MCP server and puts the table in the job summary. Everything is in `PCBENCH.md`, including the table of what was claimed against what was measured.

## Watch me (teach a job by doing it)

Say "watch me", do the job, say "done", give it a name. Jarvis saves your clicks, keys and typing as steps (`data\skills.json`)
and runs them later when you say "run <name>", or when you ask for the same thing in other words. No model is used to record, and
nothing leaves the PC. Password boxes, `.env` and key files and terminals are never recorded. Controls with no name cannot be
replayed: he stops there and hands it to you. Steps are found by name, so a job that needs exact screen positions or dragging
will not work.

## Plugins (add your own tools)

A plugin is one small Python file in the `plugins` folder. Its name, what it does and what it needs are at the top:

```python
PLUGIN = {"name": "dice", "what": "Rolls dice.", "permissions": []}  # name = the file name


def run(text: str) -> str:  # text is what you asked for; what it returns is the answer
    return "You rolled 4."
```

| Permission | What it allows |
|---|---|
| (none) | Working things out: `math`, `random`, `re`, `json`, `datetime` and the like |
| `"files"` | Reading and writing your files. Never `.env`, Jarvis's own data, or writing into Jarvis's folder. Its own place is `DATA_DIR` |
| `"internet"` | Web requests (`urllib.request`, `requests`, sockets) |
| `"PC control"` | Running programs, keyboard and mouse. This means it can do **anything** on your PC |

- Two examples: `dice` (no permissions) and `shopping` (files).
- The app's **Plugins** page lists them. Say "turn on the dice plugin": Jarvis says what it asks for and waits for your yes.
  Change the file and he asks again. "Turn off the dice plugin" needs no question.
- A file that uses something it did not declare is never run. One that tries it while running is stopped and switched off.
- Plugins need Gemini: the Groq backup and the offline model do not have them (their size limits are full).
- **This is not a sandbox.** The checks catch mistakes and plain misbehaviour; someone who sets out to get round them in
  Python may manage it. Only turn on code you have read or trust.

## Quiet hours and do not disturb
Say "quiet after 23:00" (ends at 07:00), "quiet from 22:00 to 06:00", "do not disturb", "do not disturb for an hour", "you can talk again" or "turn off quiet hours". The tray menu has **Do not disturb** too. He also goes quiet by himself while a call app (Teams, Zoom, Discord, WhatsApp, a browser and so on) uses the microphone ("quiet in calls off" stops that). During a full-screen game he still answers you out loud and still tells you what you asked for (timers, reminders, finished jobs); only news, tips and alerts stay silent ("quiet in games off" stops that too). In quiet time he still listens and answers, on screen only. Only a reminder you marked urgent is heard: "make that reminder urgent", or ask for an urgent reminder.

## Speaker lock (only YOUR voice is answered)

The TV, the radio and other people no longer get answers. Once you have enrolled, every request (after "hey jarvis", in the follow-up window,
and your yes/no to "open notepad?") is compared with your voice before Whisper or Gemini sees it, and dropped if it is someone else (`jarvis/speakerid.py`).

```powershell
git pull
.\setup.ps1                  # installs sherpa-onnx and downloads the 26 MB speaker model (once)
.\run.ps1 -Mode enrol        # you read 8 sentences, about 2 minutes. Nothing leaves the PC.
.\run.ps1                    # starts with "Speaker lock: ON ..."
```

- **How**: a small neural network (WeSpeaker ResNet34 through `sherpa-onnx`, ONNX on the CPU, no PyTorch, about 30 ms per request) turns a recording into 256 numbers that describe how a voice sounds. Your enrolment gives 8 such voiceprints (`data/voiceprint.npz`, never committed). A request must be at least `threshold` similar to one of them (cosine similarity, 1 = identical). Your mic is quiet, so the recording is cut down to its voiced parts and lifted to a standard loudness first.
- **Threshold**: chosen at enrolment from how well your own 8 clips match each other (between 0.40 and 0.55). Short answers like "yes" are judged `SPEAKER_SHORT_MARGIN` (0.08) more gently. Every check is a line in `data/speaker-scores.csv` (`time, where, score, voiced_seconds, threshold, accepted`), so you can see what the TV scored and what you scored. Set `SPEAKER_THRESHOLD=0.5` in `.env` to override.
- **Not enrolled = no lock**: Jarvis says `Speaker lock: OFF` at start-up and answers any voice, as before. `SPEAKER_VERIFY=0` turns it off. Enrol again any time (new microphone, a cold, a new room).
- **Gemini Live**: the lock also sits in front of the live stream (`StreamGate`). When someone starts talking, their first second is held back, checked, and then either sent (it is you) or replaced by silence (it is not). So your first words reach Gemini about a second later than without the lock. It cannot stop Gemini hearing the TV between your sentences if the TV is quieter than the "voiced" level; the Whisper path has no such gap.
- **Limits, honestly**: a recording of YOU (a video of you talking) would pass. Two people with very similar voices (siblings) may pass. A sore throat or shouting can lower your score: look in `speaker-scores.csv`, and enrol again if you are often dropped. It was developed with synthetic Piper voices and a file-based test; your real voice on your real mic is what `TESTING.md` asks you to check.

## Backup brain, your words, your wake word, daily check

- **Backup brain (Groq, optional).** With `GROQ_API_KEY` in `.env`, a request Gemini cannot answer goes to Groq's free API before the model on your PC. Same tools, same yes/no questions, same voice. When Groq says "too many requests" (429) he skips it quietly. Gemini Live stays the main brain; Groq is never used with `--offline`. What you say then goes to Groq.
- **Your words.** `.\run.ps1 -Mode words -Add "name, project"`. Whisper gets them as hotwords and Gemini in its instructions. He also picks up names from your corrections and from words in your logged requests.
- **Your wake word.** [WAKEWORD.md](WAKEWORD.md): record it, train it on Kaggle's free GPU, install it.
- **Daily check.** When he starts with Windows he checks the microphone, wake word, Gemini, offline model and disk once a day, and says one sentence only if something got worse. `.\run.ps1 -Mode selfcheck` shows every line.

## What you copied (clipboard)

Copy some text, then say "summarise what I copied" (or translate, fix, explain). "Fix what I copied and copy it back" puts the result on the clipboard. "What did I copy 10 minutes ago?" reads the history.

- History is up to 50 text copies from the last day, in `data\clipboard-history.jsonl`, only while Jarvis runs. `CLIPBOARD_HISTORY=0` in `.env` turns it off. The Privacy page deletes it.
- Not stored and not read: copies a password manager marks or makes, copies from a window showing `.env` or a key file, and text that looks like a password, key or `.env` lines. A short simple password copied from somewhere else can slip through.
- What he reads goes to the model that answers (Gemini when online). The Groq backup does not have these tools.

## Offline mode (Ollama)

Rule: **default = Gemini first, Ollama as fallback** (no key, no network, quota error). **`--offline` = Ollama first, Gemini as fallback** (Ollama not running). Set `JARVIS_BACKEND=ollama` in `.env` to make offline the default. Both use the same tools, so the whitelist and the yes/no confirmation guard are identical.

Setup (free): install Ollama from https://ollama.com/download, then `ollama pull qwen3.5:4b` (3.4 GB) and run `python -m jarvis --offline`.

**Which offline model.** `.\run.ps1 -Mode modelbench` measures how much video memory it takes on your card, beside Whisper. The offline brain is `qwen3.5:4b` (Apache 2.0). Before every load Jarvis looks at the card: as many layers as fit under 5.8 GB go on it and the rest run on the processor (slower, same model); during a game or above the heat limit all of it runs on the processor. If Ollama is installed but closed, Jarvis starts it without a window. `llama3.2:3b` answers only when `qwen3.5:4b` is not downloaded. `OLLAMA_MODEL` in `.env` overrides the choice.

**Facts.** Offline answers about the world either quote the offline encyclopedia and name the article, or start with "From memory, not checked:". The encyclopedia is optional: `.\run.ps1 -Mode encyclopedia` asks, then downloads Simple English Wikipedia without pictures (about 1 GB, CC BY-SA 4.0) and its reader `libzim` (GPL-3.0). A small model can still be wrong from memory; the label is there so you know to check.

Speed: replies (Gemini and Ollama) are streamed and spoken sentence by sentence, so Jarvis starts talking after the first sentence, not after the whole answer.

## Start with Windows (autostart + tray icon)

```powershell
powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1 -StartNow   # install and start it now
powershell -ExecutionPolicy Bypass -File .\uninstall-autostart.ps1           # remove it again
```

What it does: one Task Scheduler entry called "Jarvis autostart" starts `venv\Scripts\pythonw.exe -m jarvis.autostart` 30 seconds after you log in (no console window, your user only, no admin rights). That small "supervisor" shows a tray icon (green = running, orange = starting, grey = stopped, red = another Jarvis already runs) with **Open log / Restart Jarvis / Quit**, and starts `python -m jarvis --wake` as a child. A crashed Jarvis is started again (5, 10, 20, 40, 60 s apart; it gives up after 5 fast crashes in a row and says so in the log). Everything is written to `logs\autostart.log` (3 files of at most 512 KB). Only one supervisor and one Jarvis can run: a second start exits quietly, and if you started Jarvis by hand the tray turns red instead of starting a second voice.

**No internet?** At start Jarvis checks whether Gemini can be reached. If not, he begins with the local Ollama model and says so in the log (`no connection to Gemini, starting with the offline model`). If Gemini fails in the middle of a chat he switches to Ollama for 60 s (no waiting for a timeout on every question) and then tries Gemini again.

Free parts: `pystray`, `pillow` (tray icon, drawn in code) and `psutil` (all pip packages, a few MB).

## System dashboard ("how is my PC doing?")

On start (`--dashboard`, which autostart adds) Jarvis scans this PC in the background while the models load. He speaks **only urgent news, once, before the first question**, for example: "Heads up: drive C has only 8.4 gigabytes free; the graphics card is at 84 degrees. Say system status for more." Urgent means a drive under 10 GB free, the graphics card over 80 degrees, or a service down (Ollama, plus any Windows service names in `DASHBOARD_WATCH_SERVICES=Spooler,MyService` in `.env`). If nothing is urgent he says nothing. The same news is not repeated if Jarvis restarts within 6 hours (`DASHBOARD_REPEAT_HOURS`). `DASHBOARD_STARTUP=off` silences it completely.

Everything else (memory, startup programs, projects, ordinary warnings) is only reported when you ask, for example "system status", "how is my computer doing?". WHY it cannot pop up mid-conversation: the report tools (`system_check`, `system_details`) refuse to answer unless your own words are about the computer (`jarvis/intent.py`), and the prompt tells the model never to mention PC health on its own. You can ask about it: "what is using my memory?", "which programs start with Windows?", "which projects have unpushed commits?".

```powershell
.\run.ps1 -Mode dashboard     # print the whole report (no key, mic or speakers needed)
.\run.ps1 -Dashboard          # normal Jarvis + the spoken summary once
```

- **Nothing is hard-coded.** `jarvis/dashboard/probes.py` asks Windows what exists: installed apps (registry), services, startup items (Run keys, Startup folders, logon tasks), drives, RAM and the biggest programs, the NVIDIA card (`nvidia-smi`: temperature and video memory), network and Wi-Fi, Python/Ollama/WSL/git, and every git project it finds under your home folder and next to the Jarvis folder (add folders with `DASHBOARD_REPO_ROOTS=D:\code;E:\work` in `.env`). Git state is read locally (no fetch), so it works offline.
- **CPU temperature:** Windows does not give it to normal programs. Jarvis says so, and reads it automatically if you run the free LibreHardwareMonitor with Options > Remote Web Server on (port 8085). The graphics card temperature is always available.
- **Health thresholds** (`jarvis/dashboard/checks.py`), shown when you ask "system status": drive under 15 GB free (almost full under 5 GB), RAM over 85%, graphics card 80 degrees or more, Ollama not running, no internet. The much shorter **urgent** list (`checks.urgent`) is the only thing spoken at startup.
- **Every answer says how old it is** ("scanned 2 minutes ago"); scans younger than 5 minutes are reused, and the last one is saved in `data/dashboard.json`.
- **Actions** go through ONE tool, `system_action`, and only these names work: `close_program` (closes its windows), `stop_program` (ends its processes, only when you ask to stop it), `unload_ollama_models`, `clean_temp_files`, `disable_startup_item` / `enable_startup_item`, `open_folder`. The target must be something the scan found (a big program of yours, a startup item of yours, a project or drive). Each one asks a spoken yes/no first with the facts in the question ("Delete 212 files (840 megabytes) from your temp folder older than 7 days?"). Protected programs (Explorer, system services, PowerShell, Ollama itself) and anything not owned by you are refused without even asking. No shell is ever run.

## What works with no internet

Jarvis checks the connection before each request, and about twice a second during a Live conversation. When it is gone he switches to this PC, says it once ("I'm offline. Still working: ...") and keeps that one voice until the chat ends. When Gemini answers again he says "Back online." Ask "what works offline?" any time.

| Works offline | How | Limits |
|---|---|---|
| Time, date, sums, percentages | Fast rules, no model | One sum at a time |
| Timers (set, list, how long left, cancel) and reminders at a clock time | Fast rules, then the model | Kept through a restart |
| Research with a cited report ("research heat pumps"), lookups "in the background" | Gemini free tier, else the offline model | Keep talking; he says when it is done. Needs the internet. NOT TESTED on a real PC |
| Routines at a time: "every morning, open YouTube and tell me the weather" | Fast rules, then the model | Run while Jarvis is on, or up to 5 hours late. NOT TESTED on a real PC |
| News watches: "watch for news about load shedding" | Fast rules, then the model | Google News RSS and GDELT, no key. Speaks only for a new story on two or more sites; cited list in the app. NOT TESTED on a real PC or the live feeds |
| Find a file by name and open it | The model | Names only; secret files are left out |
| Notes (take a note under X, search my notes) | Fast rules; search by meaning needs Ollama | |
| Facts about you (remember that my X is Y, what is my X) | Fast rules | |
| Open apps, folders, shortcuts, volume, click by name | Fast rules, with yes/no where it matters | Multi-step PC jobs need Gemini |
| Reading the screen ("what is on my screen") | Windows window text, then Windows OCR | Reads the words; does not solve or explain them |
| Chat and other requests | Local Ollama model | Weaker than Gemini |
| Facts about the world | Offline encyclopedia if installed, else the model's memory, labelled | |

| Does not work offline | What he does |
|---|---|
| Web search, news, weather, scores, prices | Says it needs the internet |
| StudyStash search | Searches your local notes instead and says so |
| Looking at pictures, clicking through web pages | Says it needs Gemini |

`tests/test_offline_notice.py` and `tests/test_offline_upgrade.py` check these with the network blocked. `.\run.ps1 -Mode offline40` runs 40 tasks on your PC, including questions with a wrong fact in them.

## Offline mode results

Target: under **1 second** from the end of your speech to the first sound (`transcribe + llm_first_sentence + first_speech`).

**These cells are empty on purpose.** The tests here ran in the cloud without your GPU, so no numbers are invented. Run `.\run.ps1 -Mode bench` on your PC and paste the table it prints:

| backend | transcribe median (s) | llm_first_token median (s) | llm_first_sentence median (s) | first_speech median (s) | total median (s) | p95 total (s) | under target? |
|---|---|---|---|---|---|---|---|
| ollama (your offline model) | | | | | | | |
| gemini (gemini-3.5-flash) | | | | | | | |

If Ollama misses the target, the biggest levers are a smaller model (`llama3.2:3b`), a shorter system prompt, and `OLLAMA_NUM_CTX=2048`.

## Barge-in (talk over Jarvis)

**In a Live conversation** just talk over him: his voice is taken out of what the microphone hears (`jarvis/echo.py`) and he stops when you say something. This needs your voiceprint (`.\run.ps1 -Mode enrol`), so a TV cannot stop him. If his own voice still comes back through very loud speakers, the microphone is shut while he talks, as before.

The rest is about the offline path. On by default in wake mode (`-NoBargeIn` turns it off for one run). In the default `BARGE_MODE=wake` only "hey jarvis" (score `INTERRUPT_THRESHOLD`), the words "stop" or just "(hey) jarvis" heard by Whisper (`WORD_STOP`, see `jarvis/wordstop.py`) or Esc pressed twice stop him; plain talking over him does not. The rest of this paragraph describes `BARGE_MODE=voice`. While Jarvis speaks the mic stays open; when you talk he stops within a fraction of a second, the sentence he was saying is cut, the rest of the reply is never spoken, and what you say next is taken as your next request (no wake word needed). The history keeps only what you heard, marked `[interrupted by the user]`.

His own voice comes back through your mic, so a frame counts as you only if the voice detector is sure (`BARGE_VAD`, default 0.6), you are clearly louder than his echo (`BARGE_ECHO_MARGIN`, default 1.5; the echo level is learned while he talks) and louder than `BARGE_MIN_LEVEL` (default 0.003; lower it for a very quiet mic), and about `BARGE_MIN_MS` (default 100, about 4 frames; "stop" is only 130-160 ms) of voiced frames happen within a short window (small dips between words are forgiven). If he stops himself: raise `BARGE_ECHO_MARGIN` or `BARGE_VAD` in `.env`, lower the speaker volume, or use headphones. If he ignores you: lower them. Only works with `--wake`; the tests use fake audio, so the numbers need your PC.

## Backchannels ("mm-hm")

`.\run.ps1 -Mode wake -Backchannel`. Off by default. If you talk for more than `BACKCHANNEL_MIN_SECONDS` (6) and pause for 0.4 s, Jarvis says a quiet "mm-hm" or "uh-huh" (`BACKCHANNEL_PHRASES`), then waits at least `BACKCHANNEL_COOLDOWN` seconds (12) before the next. It never happens during a yes/no question. While the sound plays, that moment is not counted as a pause, so the end of your request is detected up to about half a second later when one fired. Piper reads the text, so the sound is a spoken "mm-hm", not a human hum: change the phrases if you dislike them.

## Avatar window (optional face)

`.\run.ps1 -Mode wake -Avatar` (or `python -m jarvis --voice --avatar`). Off by default. Opens a browser window with your HoloLab guide head (or the built-in head): the mouth follows how loud Jarvis's voice is and the eyes blink every 4 seconds. Keep the window visible (browsers pause hidden tabs). It needs Jarvis's voice (not `--mute`).

If you have a `guide.glb`, first match wins: `JARVIS_AVATAR_PATH` in `.env`, then `..\hololab\public\avatar\guide.glb`, then `data\avatar\guide.glb`. If there is none, Jarvis draws a simple built-in stylised head instead (no download, no extra files) with the same lip sync and blinking. Nothing is ever downloaded.

The model is your face, so `.gitignore` blocks `*.glb` and a test fails if any model or image is ever committed. three.js (MIT) is copied into `jarvis/avatar_web/vendor/` so the window needs no internet.

## Voice notes

- Setup downloads the Whisper `small.en` model (about 0.5 GB).
- With the Offline pack, Whisper is `large-v3-turbo` on the GPU (int8_float16, beam 5) and is told your words (`WHISPER_HOTWORDS`: Jarvis, YouTube, Chrome, Google; add your own name and words in `.env`) so "Hey Travis" becomes "Hey Jarvis". It needs about 2 GB of free VRAM (a one-time 1.6 GB download).
- If the GPU is missing, has less than `WHISPER_VRAM_MB` free, is at `GPU_WARN_C` degrees or hotter, or CUDA fails to load, Jarvis prints why and uses `small.en` on the CPU. A GPU that heats up while Jarvis runs is checked every 20 s and Jarvis moves to the CPU until it has cooled by 5 degrees.
- `WHISPER_DEVICE=cpu` in `.env` never touches the GPU (then `WHISPER_MODEL=base.en` is the fast option).

## GPU-safe defaults

Built for a GTX 1660 SUPER (6GB) in an airflow-limited case: Whisper on the CPU (int8), the offline model is `qwen3.5:4b` (nothing over 4B by default, and only the part that fits goes on the card), Ollama frees the model 60 s after the last question (`OLLAMA_KEEP_ALIVE`), and the avatar only opens with `--avatar`. `.\run.ps1 -Mode doctor` prints the GPU temperature and VRAM (read with `nvidia-smi`) and warns at 80 C (`GPU_WARN_C`).

## Speech notes

- Default voice is Piper `en_GB-alan-medium`. Kokoro-82M (Apache 2.0, British male `bm_george`) is opt-in: `TTS_ENGINE=kokoro` in `.env` and `pip install -r requirements-kokoro.txt` (on the author's PC it sounded more robotic than Piper and paused at full stops). If Kokoro fails, Jarvis prints a warning and uses Piper. It runs on the CPU by default.
- Kokoro only: install espeak-ng (`winget install eSpeak-NG.eSpeak-NG`); `.\run.ps1 -Mode doctor` checks it.
- Piper voice files live in `voices/` (git-ignored). Switch Piper voice with `PIPER_VOICE=...` in `.env`.
- Wake mode plays a soft hum while Jarvis thinks (`THINKING_SOUND=0` turns it off). The wake chime is **off** by default: the tray icon shows the state instead (grey idle, green listening, blue thinking, orange speaking). `WAKE_CHIME=1` brings the ding (and the follow-up beep) back.
- If the voice file is missing, Jarvis prints a warning and carries on in text-only mode.

## Wake word notes

- First `--wake` run downloads the small openWakeWord models (a few MB) automatically.
- The mic is closed while Jarvis speaks, so he never triggers on his own voice.
- Triggers by accident? Raise `WAKE_THRESHOLD` in `.env` (default 0.50; two 80 ms blocks in a row must reach it, `WAKE_FRAMES`, or one block must reach 0.60, `WAKE_STRONG`). Never triggers? Lower it to 0.35. Every wake is written to `data/wake-triggers.csv` (time, how, score, text): open it to see which wakes were false. A quiet mic is lifted automatically before the model hears it (`WAKE_GAIN=auto`; a number such as `3` fixes it, `1` turns it off). `WAKE_DEBUG=1` prints near-miss scores. If the wake model misses, a backup catches it: when you pause after a short phrase, Whisper checks it for "jarvis" (`WAKE_WORDS=0` turns that off). One microphone stream is opened at start and shared by everything that listens.
- Only one Jarvis can run at a time (a lock on `data\\jarvis.lock`, freed by the system even after a crash).
- `.\run.ps1 -Mode selftest` walks through every real-life situation out loud and saves a log to paste back. How the loop works: `docs/VOICE_LOOP.md`.
- After "hey jarvis", say your request; Jarvis stops recording after about 0.8s of silence.

## Memory notes

- The last 20 messages are reloaded when Jarvis starts; saved facts are added to his instructions.
- Try: "Remember that my favourite subject is physics", then restart and ask "What's my favourite subject?".
- Try: "Add a note under maths: the derivative of x squared is 2x", then "Search my notes for derivative".
- Delete everything by deleting the `data` folder.

## Safety: two lists, nothing else (`data\my-rules.txt`)

Everything that is not on these two lists, he just does.

- **Ask first** (yes/no): delete, send, post, buy, install, run a command, close truly unsaved work. You can edit the words in `data\my-rules.txt` (made the first time Jarvis starts). Insisting ("I'm asking you to close it") counts as yes; if unclear he asks once more.
- **Never** (even if you say yes): typing passwords, payments, any input in online games, any input in chess against people. These are locked in the code (`jarvis/myrules.py`, `jarvis/chesspage.py`); in the file you can only ADD windows: `window: words in the title`.
- Also kept, because they follow from the lists or your own words: no pictures of password or bank pages or `.env`/key files are sent to Google, no engine help against people, "only type it" means no Enter, and `open_app` accepts only a plain app name (so no command can hide in a name).
- Gemini never gets a raw shell. Features are all on by default except `phone`.
- Before every click, key or typing he checks the right window is in front.

## Hidden problems: what protects you
- He says "saved", "removed" or "sent" only when a tool did it and it could be read back.
- Speech heard before "hey jarvis" is counted, never written. Old logs: `.\run.ps1 -Mode cleanlog` (asks first).
- Text on a page, in a file or on the screen is never an order (`jarvis/pagetext.py`).
- After `-Mode enrol`, a yes to delete, send, buy, install or run must be in your voice.
- Once a day your database, rules and settings are copied to `data\backup` (7 days kept, never `.env`). A broken one is restored at start.

## What the PC does before the model
While Live runs, only a whole-sentence stop, "open X", "close X" and the exact switches and PC commands (volume, brightness ...) are done without the model. Every other sentence goes to the model, which uses its tools.

## Browser agent

Jarvis has his own Edge window with its own profile (`data\edge-profile`; `BROWSER_CHANNEL=chrome` in `.env` for Chrome), so your tabs are never touched. He reads a page's buttons, links and text before he clicks, checks the page reacted, and says plainly when it did not.

- **Jobs:** "find the price of X on that site and compare it". A job of several steps goes to the strongest free Gemini model; each one is logged with its model and result in `data\agent-tasks.jsonl`.
- **Saved scripts:** a job that worked is replayed next time with the same words, with no model call. If the page changed, the model does it again.
- **Teach once:** say "watch me and call it check my marks", do the steps in his window, say "done". Password boxes are never read.
- **Safety:** submitting, sending, buying and deleting ask you yes or no, also in saved scripts. Payments and passwords are never done.
- **Hidden window:** rehearsals, research and overnight retries run signed out, and everything that would send data is cut off.
- **Offers:** at most one small notification every 45 minutes, never during games. "No more offers" stops them.
- **Why:** the app's Why page shows what he saw and chose.
- **Off:** "turn off browser agent".

## Tests: 20 sample commands

```powershell
python -m unittest discover tests -v          # offline, fake Gemini, takes a second
$env:JARVIS_LIVE = "1"; python -m unittest tests.test_commands -v   # real Gemini, ~3 minutes
Remove-Item Env:JARVIS_LIVE
```

- The table is `CASES` in `tests/test_commands.py`: what you say, which tools should be called, whether he should ask for confirmation, and what should happen.
- Offline mode checks our code with a fake Gemini that replays the expected calls. Live mode checks that real Gemini picks the right tools (apps are never really opened, searches are faked). Live mode waits 7s between commands for the free-tier limit (`JARVIS_LIVE_DELAY` changes it).

## Latency log

- Every answered request appends a line to `data/latency.log`: `record` (seconds of speech captured), `transcribe`, `gemini`, `confirm` (time you took to answer yes/no, kept out of the others), `first_speech` (time until Jarvis starts talking) and `to_first_word` (transcribe + gemini + first_speech = how long you wait after you stop talking).
- `python -m jarvis --latency` prints average, median, p95 and max per step. Typed mode logs only `gemini`.
- Each spoken answer also prints a `[latency]` line (wake, end of speech, Whisper, first token, first sound). For a faster but less accurate setup see "Speed" in TESTING.md (`WHISPER_MODEL=base.en`, `ENDPOINT_SILENCE=0.6`, both opt-in).

## StudyStash search (optional)
Add these to your `.env` (never commit it):
```
STUDYSTASH_URL=https://your-app.onrender.com
STUDYSTASH_EMAIL=you@example.com
STUDYSTASH_PASSWORD=your-studystash-password
```
Jarvis logs in by itself because StudyStash access tokens expire after 15 minutes. You can put an access token in `STUDYSTASH_TOKEN` instead, but it will stop working quickly.
Try: "Search StudyStash for derivatives". If the server is asleep you will see `waking StudyStash…` (Render's free tier needs up to a minute). If it never wakes, Jarvis says so and searches your local notes instead.

## Notes search
- Notes search looks for your words first. If no note has them it searches by meaning (at most 2.5 s): Jarvis embeds each note once with `nomic-embed-text` (already in Ollama; about 270 MB) and keeps the vectors in `data/jarvis.db`. Works offline. If Ollama is not running or is still loading, it says the meaning search was not available.
- `.env` options: `EMBED_MODEL` (default `nomic-embed-text`). Ollama is asked to unload models 60 seconds after use, so the GPU is free again.


## Reliability: echo guard, mishearing filter, read-back (read this if he cuts off, answers nothing you said, or acts on a mishearing)

- **While he speaks, only "hey jarvis" can stop him** (`BARGE_MODE=wake`, default). His own voice, the TV and other people cannot, because the wake word must score above `INTERRUPT_THRESHOLD` (0.70) twice in a row. After he finishes, the mic is ignored for `SPEAK_COOLDOWN` seconds (0.8) so the room echo dies. The old "any loud voice stops him" rule is `BARGE_MODE=voice`.
- **Mishearing filter** (`jarvis/guard.py`): Whisper output is believed only if the recording had at least `MIN_SPEECH_SECONDS` of voice, was louder than `MIN_PEAK_LEVEL`, and each segment passes Whisper's own confidence numbers (`NO_SPEECH_MAX`, `LOGPROB_MIN`, `COMPRESSION_MAX`). Known phantom phrases ("thank you for watching", "subtitles by...") are dropped. Silence and phantoms get **no reply**; real speech he is unsure of gets one "Sorry, say that again?".
- **Actions are confirmed**: before opening an app, deleting a note, forgetting a fact, clearing history or changing the PC he asks one short question such as `Open Notepad?` and waits for a clear short "yes". Silence, a long ramble or anything unclear is a no. Questions and chat need no confirmation. Saving a note or fact is not confirmed (it is easy to undo).
- **Old topics do not leak**: after `CONTEXT_IDLE_SECONDS` (120) without a question the chat context is forgotten. Saved facts and notes stay.
- **Why did he stop?** Every reply adds a line to `data/interruptions.jsonl`: finished / interrupted / error, and for an interruption what triggered it (wake word score, mic level, speaker level, seconds into the reply). `data/wake-triggers.csv` has every wake.

## Live subtitles (captions)

A small, always-on-top, click-through bar at the bottom of the screen, like movie subtitles: white text on a dark translucent background, at most 2 lines, fading 4 s after the last words. It shows what Jarvis **heard** (live while you talk, then the final text), then **his reply** in a different colour (light blue) as he speaks. Words Whisper was unsure of are **greyed**, so you can see a mishearing at once.

- On by default. Switch off or on from the tray menu ("Show captions") or with `CAPTIONS=0` in `.env`. It uses tkinter, which ships with Python, and the CPU only (never the GPU).
- Live words use the small `tiny.en` Whisper model: a **~75 MB download the first time**. `CAPTION_PARTIALS=0` skips it; you then get captions when you finish speaking.
- The bar only watches. It listens to the mic only while Jarvis listens to you, so it never captions his own voice as yours (the echo guard and cooldown still apply).
- Settings: `CAPTION_FADE`, `CAPTION_FONT_SIZE`, `CAPTION_BOTTOM_PX`, `CAPTION_LOW_CONF` (see `.env.example`).

## Human-like tests (`humantest` and `roomtest`)
`.\run.ps1 -Mode humantest` runs made-up people (Piper voices) with generated TV, music and kitchen noise through the real wake word, voice detector, Whisper and voice loop from audio files, and scores it: correct wakes, false wakes, replies to things nobody said, actions without a spoken yes, self-interruptions, and cut-off answers in 2nd and 3rd turns. `.\run.ps1 -Mode roomtest` does a 10-minute version through your real speakers and microphone. The honest results, with before and after the reliability fixes, are in [HUMANTEST.md](HUMANTEST.md); how to run them is in [TESTING.md](TESTING.md). Code: `jarvis/humantest/` (delete it and `data/humantest` and the feature is gone; Jarvis never imports it).

