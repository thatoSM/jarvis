# Jarvis

A voice assistant built in stages. **Stage 2: push-to-talk voice input.**

Chat in the terminal with Gemini Flash. Jarvis can tell the time, open Notepad/Calculator/Chrome, and search the web.

## Setup (Windows PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env   # paste your GEMINI_API_KEY, save, close
python -m jarvis            # text chat
python -m jarvis --voice    # hold F9 to talk
```

If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Layout

- `jarvis/main.py` - terminal chat loop
- `jarvis/brain.py` - Gemini conversation + function calling
- `jarvis/tools/` - tool registry (`__init__.py`) and one file per tool
- `jarvis/config.py` - settings loaded from `.env`
- `jarvis/audio.py` - push-to-talk recording (hold F9)
- `jarvis/stt.py` - faster-whisper transcription (GPU, CPU fallback)

## Voice notes

- First `--voice` run downloads the Whisper `small.en` model (~500MB).
- If the GPU fails, Jarvis prints why and falls back to CPU automatically.
- Change the model with `WHISPER_MODEL=base.en` in `.env` if CPU is too slow.
