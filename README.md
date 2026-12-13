# Jarvis

A voice assistant built in stages. **Stage 6: safety, tests, latency.**

Chat in the terminal with Gemini Flash. Jarvis can tell the time, open Notepad/Calculator/Chrome, and search the web.

## Quick start (Windows PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # once: venv, packages, voice, models, .env
.\run.ps1                                              # menu: text / voice / wake / tests
```

See `TESTING.md` for what to check on your PC.

## Manual setup (what setup.ps1 does)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env   # paste your GEMINI_API_KEY, save, close
python -m piper.download_voices en_GB-alan-medium --download-dir voices   # one-time, ~60MB
python -m jarvis            # text chat, spoken replies
python -m jarvis --voice    # hold F9 to talk
python -m jarvis --wake     # always listening: say "hey jarvis", then your request
python -m jarvis --mute     # no speech (works with --voice too)
python -m jarvis --new      # forget the saved chat history (facts and notes stay)
python -m jarvis --latency  # print the speed summary (needs no API key)
python -m jarvis.doctor     # check packages, models, voice and key; prints the fix for each problem
python -m unittest discover tests   # run all tests offline (no key, no mic)
```

If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Layout

- `jarvis/main.py` - terminal chat loop
- `jarvis/brain.py` - Gemini conversation + function calling
- `jarvis/tools/` - tool registry (`__init__.py`) and one file per tool
- `jarvis/config.py` - settings loaded from `.env`
- `jarvis/audio.py` - push-to-talk recording (hold F9)
- `jarvis/tts.py` - Piper voice, speaks sentence by sentence
- `jarvis/wake.py` - openWakeWord detection + silero-vad end-of-speech recording
- `jarvis/memory.py` - SQLite database (`data/jarvis.db`, git-ignored): chat history, facts, notes
- `jarvis/tools/memory_tools.py` - `remember_fact` / `recall_facts`
- `jarvis/tools/notes.py` - StudyStash notes: `add_note`, `list_notes`, `search_notes`
- `jarvis/tools/studystash.py` - `search_studystash`: searches your StudyStash app, falls back to local notes
- `jarvis/confirm.py` - `@destructive` yes/no guard for risky tools
- `jarvis/latency.py` - timing log (`data/latency.log`) + summary
- `tests/` - memory, latency and doctor tests, the 20-command table (`test_commands.py`), a real-Gemini-library flow test (`test_sdk_flow.py`), and `windows_smoke.py` (real Piper/Whisper/wake-word checks, run by Windows CI)
- `jarvis/stt.py` - faster-whisper transcription (GPU, CPU fallback)
- `jarvis/doctor.py` - checks everything is installed and prints the fix for what is not (`.\run.ps1 -Mode doctor`)

## Voice notes

- First `--voice` run downloads the Whisper `small.en` model (~500MB).
- If the GPU fails, Jarvis prints why and falls back to CPU automatically.
- Change the model with `WHISPER_MODEL=base.en` in `.env` if CPU is too slow.

## Speech notes

- Voice files live in `voices/` (git-ignored). Switch voice with `PIPER_VOICE=...` in `.env`.
- If the voice file is missing, Jarvis prints a warning and carries on in text-only mode.

## Wake word notes

- First `--wake` run downloads the small openWakeWord models (a few MB) automatically.
- The mic is closed while Jarvis speaks, so he never triggers on his own voice.
- Too many false triggers? Raise `WAKE_THRESHOLD` in `jarvis/wake.py`. Never triggers? Lower it to 0.3.
- After "hey jarvis", say your request; Jarvis stops recording after about 0.8s of silence.

## Memory notes

- The last 20 messages are reloaded when Jarvis starts; saved facts are added to his instructions.
- Try: "Remember that my favourite subject is physics", then restart and ask "What's my favourite subject?".
- Try: "Add a note under maths: the derivative of x squared is 2x", then "Search my notes for derivative".
- Delete everything by deleting the `data` folder.

## Safety: confirm before destructive actions

- `open_app`, `delete_note`, `forget_fact` and `clear_chat_history` are marked `@destructive` (see `jarvis/confirm.py`). Before they run, Jarvis asks "yes/no". Typed mode: type yes or no. `--voice`: hold F9 and say it. `--wake`: just answer after he asks.
- Anything unclear, silence, or "no" cancels. The tools stay whitelisted: Gemini never gets a raw shell.
- Blocked apps (not Notepad/Calculator/Chrome) are refused straight away without a question.
- To mark a new tool risky, put `@destructive("Do X?")` above it; `DESTRUCTIVE` in `jarvis/tools/__init__.py` lists them automatically.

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

## StudyStash search (optional)
Add these to your `.env` (never commit it):
```
STUDYSTASH_URL=https://your-app.onrender.com
STUDYSTASH_EMAIL=you@example.com
STUDYSTASH_PASSWORD=your-studystash-password
```
Jarvis logs in by itself because StudyStash access tokens expire after 15 minutes. You can put an access token in `STUDYSTASH_TOKEN` instead, but it will stop working quickly.
Try: "Search StudyStash for derivatives". If the server is asleep you will see `waking StudyStash…` (Render's free tier needs up to a minute). If it never wakes, Jarvis searches your local notes instead.
