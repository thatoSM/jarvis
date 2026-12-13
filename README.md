# Jarvis

A voice assistant built in stages. **Stage 5: memory + notes.**

Chat in the terminal with Gemini Flash. Jarvis can tell the time, open Notepad/Calculator/Chrome, and search the web.

## Setup (Windows PowerShell)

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
python -m unittest discover tests   # run the memory tests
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
- `tests/test_memory.py` - tests using a throwaway database
- `jarvis/stt.py` - faster-whisper transcription (GPU, CPU fallback)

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
