# Jarvis

A voice assistant built in stages. **Stage 1: text chat with tools.**

Chat in the terminal with Gemini Flash. Jarvis can tell the time, open Notepad/Calculator/Chrome, and search the web.

## Setup (Windows PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env   # paste your GEMINI_API_KEY, save, close
python -m jarvis
```

If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Layout

- `jarvis/main.py` - terminal chat loop
- `jarvis/brain.py` - Gemini conversation + function calling
- `jarvis/tools/` - tool registry (`__init__.py`) and one file per tool
- `jarvis/config.py` - settings loaded from `.env`
