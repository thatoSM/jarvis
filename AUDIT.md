# Audit: Jarvis `main` against the stage plans

Method: read the project plan and PRs #1-#10, traced each feature from the `python -m jarvis` flags down to the real library call, then ran what could be run for real: the real google-genai library against a local fake Gemini server, and the real Piper, Whisper, openWakeword and silero-vad libraries on a Windows machine in GitHub Actions (`.github/workflows/windows.yml`). Status key: **Verified** = a real library or machine ran it. **Fixed** = was broken or misleading, now fixed. **Needs PC** = only your hardware or accounts can check it (listed again at the bottom).

| Feature | Claimed | Actual | Status | Fix |
|---|---|---|---|---|
| Gemini chat + function calling (stage 1) | Text chat with tools | `Brain.__init__` let the Gemini client be garbage-collected; the library closes its connection then, so **every message would have failed** with "client has been closed". Earlier tests replaced the whole library with a fake, so nothing noticed. | **Fixed** | PR #11: `self.client` kept alive; `tests/test_sdk_flow.py` runs `Brain` through the real library against a fake local server (tool list sent, `open_app` runs, a "no" blocks it, history replayed after restart). |
| Tool schemas | Gemini reads type hints and docstrings | All 12 tools, including the `@destructive`-wrapped ones, produce valid declarations in the real library and reach the (fake) server. | Verified | none needed |
| `get_time`, `open_app`, `web_search` | Work as described | Whitelist and refusal logic tested. `web_search` real call is exercised by Windows CI (a DuckDuckGo block only warns). `open_app` uses `cmd /c start`, which only exists on Windows. | Verified (logic) / Needs PC (really opening apps) | none needed |
| F9 push-to-talk (stage 2) | Hold F9, speak, release | `pynput` and `sounddevice` import on Windows. Recording itself needs a key press and a mic. | Needs PC | none possible |
| silero-vad (stack list) | Listed in the stack | Not used for push-to-talk; Whisper's own `vad_filter` does that job (stated in PR #2). silero-vad-lite **is** used for end-of-speech in `--wake` and Windows CI checks it separates speech from silence. | Verified | none needed |
| Whisper on GPU (stage 2) | `small.en`, GPU, CPU fallback | The nvidia-* pip wheels put `cublas64_12.dll` and `cudnn64_9.dll` where `stt.py` looks (checked on Windows). CPU fallback ran for real on a machine with no GPU, and Whisper correctly heard Piper's speech. The GPU path itself needs your GTX 1660 SUPER. | Verified (DLLs, CPU) / Needs PC (GPU) | none needed |
| Piper voice (stage 3) | Alan voice, sentence by sentence | Voice download, load and synthesis work on Windows; one audio chunk per sentence as `tts.py` assumes. `speak()` + `wait()` do not hang when playback fails. Hearing it needs speakers. | Verified / Needs PC (sound) | setup.ps1 now uses `piper_tts.download_voices` (old `piper` name is removed in Piper 2.0), falling back to the old one |
| Wake word (stage 4) | "hey jarvis" | Model download, load and scoring work with onnx on Windows; the score key really is `hey_jarvis`. Whether it triggers for your voice and rejects TV is only testable by ear. | Verified (load/score) / Needs PC (triggering) | none needed |
| SQLite memory (stage 5) | History, facts | Real SQLite in the tests; history replay to Gemini now checked through the real library. | Verified | covered by PR #11 test |
| StudyStash notes (stage 5) | Local notes tool | Works, but is a **separate local notes table**, not the StudyStash app. This was a guess in PR #5; the real app is reached by `search_studystash`. Nothing writes *to* the app. | Observation | none: say if you want `add_note` to post to StudyStash |
| Confirmations (stage 6) | yes/no before destructive actions | `open_app`, `delete_note`, `forget_fact`, `clear_chat_history` are all guarded and listed in `DESTRUCTIVE`. Yes and no verified through the real library. Not guarded by design: `remember_fact` (replaces an old value of the same key), `add_note`. Voice yes/no needs a mic. | Verified / Needs PC (voice) | none needed |
| Latency log (stage 6) | Per-step timings | Wired in text, `--voice` and `--wake`; summary tested. Real numbers need real audio. | Verified (wiring) / Needs PC (numbers) | none needed |
| 20 test commands | 20 commands | Offline mode uses a fake Gemini, so it checks our code, not Gemini's choices. `JARVIS_LIVE=1` checks the real model. | Mock-only by default | run the live mode once on your PC (TESTING.md stage 6) |
| StudyStash search | Search your app, fallback to notes | Registered in `ALL_TOOLS`; HTTP, login, retries and fallback tested against mocks only. The real server, and the endpoint `/api/items?q=` and login `/api/auth/login`, were never called. If `STUDYSTASH_URL` is `http://`, your password would travel unencrypted; use `https://`. | Needs PC (your URL and login) | TESTING.md "StudyStash search" |
| Command-line flags | `--voice --wake --mute --new --latency` | A typo like `--voce` silently started text mode. | **Fixed** | PR #14: unknown options stop with the valid list |
| `setup.ps1` | One-command setup | Ran start to finish on Windows PowerShell 5.1 + Python 3.12. But failures were vague, and it never checked that things loaded or that the key was present. | **Fixed** | PR #13: every step stops with a red `SETUP STOPPED` + `HOW TO FIX`; step 7 runs `jarvis.doctor`; Windows CI proves the missing-key and bad-voice paths exit 1 |
| `run.ps1` | Menu and modes | Modes map to the real flags. Added `-Mode doctor`. | Verified | PR #13 |
| `requirements.txt` | Everything installs | Resolves and installs on Windows Python 3.12 (CI). Versions are not pinned, so a future release could break something; the Windows CI job will show it. | Verified (today) | watch the CI badge |
| TESTING.md accuracy | Matches the program | Said `Whisper ready on cuda` (program prints `GPU`) and `Ran 34 tests` (there are ~50). | **Fixed** | PR #14 |
| Offline mode (Ollama) | Local model, same tools, Gemini fallback | Tested against a fake Ollama server speaking the documented `/api/chat` format (stream, tool calls, tool results, unknown tool refused, `no` blocks `open_app`, fallback both ways). Never run against real Ollama or the real model. | Mock-only / Needs PC | TESTING.md "Offline mode" |
| Streaming speech | First sentence spoken before the reply ends | Gemini streaming verified through the real google-genai library against a fake SSE server (tool runs, "no" blocks it, sentences arrive); Ollama against a fake server. Audio itself not heard. | Verified (logic) / Needs PC (sound) | TESTING.md "Streaming speech" |
| Barge-in | Your speech stops Jarvis, no self-interruption | Detector, echo learning, mic watcher, speaker interrupt (queue drain, generation tags, what-was-heard) and the history marking tested with fake audio, a fake voice detector and a fake sound device. The real mic, real echo and the thresholds were never tried. | Mock-only / Needs PC | TESTING.md "Barge-in" |
| Backchannels | Optional quiet "mm-hm" in long speech | Policy (min speech, pause, cooldown, never during yes/no) and the recorder tested with a fake mic, fake voice detector and fake speaker. How it sounds and whether the mic hears it as speech are untested. | Mock-only / Needs PC | TESTING.md "Backchannels" |
| Avatar window | Optional `--avatar`: HoloLab head, lip sync from Piper loudness, blink, offline after one download | Loudness/mouth/blink maths, file lookup order, download (mocked: 404, offline, non-GLB), the local server (only serves its own files, rejects other Host names) and a test that fails if a model or face image is tracked are in the unit tests. A throwaway one-triangle GLB rendered in headless Chromium with the vendored three.js (page loads, model loads, no console errors). Your real `guide.glb`, its blendshape names, framing and how the mouth looks were never seen. | Mock + headless render / Needs PC | TESTING.md "Avatar window" |

## Needs PC testing

These cannot be checked in the cloud or on a CI machine. Steps are in `TESTING.md`.

1. Your real `GEMINI_API_KEY` and model name (stage 1).
2. Opening Notepad, Calculator and Chrome for real (Chrome must be findable by `start chrome`).
3. Your microphone and speakers: F9 recording, spoken replies, no gaps between sentences.
4. Whisper on the GTX 1660 SUPER (`Whisper ready on GPU`) and its speed.
5. "hey jarvis" triggering for your voice, and staying quiet for TV and Jarvis himself.
6. Voice yes/no confirmations in `--voice` and `--wake`.
7. Real latency numbers.
8. StudyStash search with your URL (https) and login.
9. The optional live 20-command run.

Run `.\run.ps1 -Mode doctor` first; it names what is missing before you test anything.
10. Offline mode: Ollama install, the real model's tool calling, VRAM fit next to Whisper, and the speed table (`.\run.ps1 -Mode bench`).
11. Streaming speech sounds natural (no gaps or half sentences).
12. Barge-in on real speakers: stops quickly, does not trigger on his own voice, and the `BARGE_*` values suit your room.
13. Backchannels sound natural, are quiet enough and do not delay or cut your request.
14. Avatar window: your real `guide.glb` renders, mouth/blink look right, head framing, behaves offline after the first download.
