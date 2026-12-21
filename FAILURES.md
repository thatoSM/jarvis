# What can go wrong, and what Jarvis does about it

For every failure the rule is: stop safely, say what happened in one sentence, never claim success, then recover or name the fix.

**Test** column: `caused in CI` means the failure is made on purpose in an automated test. `NOT TESTED` means it needs your PC.

| Failure | How it is noticed | What Jarvis does | What he says | Test |
|---|---|---|---|---|
| Internet drops mid-task | The Live connection errors | Ends the conversation, uses local ears next time | "The connection dropped, so I may not have finished; check what was done and ask me again." | Text path: `test_offline_notice.py`. Live drop mid-sentence: NOT TESTED |
| Gemini rate limit or quota | Error 429 | Tries Flash-Lite, then the local model | "Gemini isn't working because the free quota is used up for now..." | caused in CI (`test_gemini_fallback.py`) |
| Gemini overloaded | Error 503 | Same chain | "...Google's servers are overloaded..." | caused in CI |
| Expired or wrong API key | Error 401 or 403 | Same chain | "...the API key was refused (put a new free one in the .env file)..." | caused in CI (`test_gemini_failure_honesty.py`) |
| Ollama down | The local port does not answer | Stays online-only; says so if both are gone | One sentence naming both failures | caused in CI (`test_ollama.py`) |
| Video memory full | Whisper raises "out of memory" | Finishes on the CPU | Printed: hearing on the CPU | NOT TESTED on a GPU (more in ROADMAP item 11) |
| Disk nearly full / full | Free space under 2 GB at start; write errors | Warns at start; says it could not finish | "Your disk is full, so I could not finish; free some space and ask again." | caused in CI (pretend disk) |
| GPU overheating | nvidia-smi temperature | Whisper moves to the CPU | Printed | caused in CI (`test_stt_accuracy.py`); games: ROADMAP item 11 |
| Microphone unplugged | The audio stream errors | Waits and reopens it | Printed: "I lost the microphone... Plug it back in" | caused in CI (pretend stream); real unplug NOT TESTED |
| Speakers unplugged | Playback error | Looks for audio devices again | Printed: check your speakers | NOT TESTED |
| Microphone muted, too quiet, clipping, wrong one | `jarvis/michealth.py` | Says it once | The fix, naming Windows Sound settings | caused in CI (`test_master_hearing.py`); real mic NOT TESTED |
| PC sleeps and wakes | Microphone stops delivering | Reopens it (same as unplugged) | Printed | NOT TESTED. Timers that should have ended during sleep ring late |
| Screen locked | Windows input desktop cannot be opened | Refuses the click or key | "Your screen is locked, so nothing was done..." | caused in CI (pretend); real lock screen NOT TESTED |
| Two monitors, display scaling | Not detected | Clicks are re-checked against the screen list before acting | "The screen changed, so I did not click" | NOT TESTED |
| Popup covers the target | Screen re-read before each click | Does not click | Same | caused in CI (`test_pc_control.py`) |
| Administrator window in front | Window belongs to an elevated program | Refuses (Windows would silently drop the input) | "The window in front runs as administrator..." | caused in CI (pretend); real UAC NOT TESTED |
| An app updated and moved things | Element check fails | See ROADMAP item 5 | "That did not work" plus what he saw | partly (`test_pc_verify.py`) |
| A Jarvis update fails | He does not come back after restart | Puts the old version back | "...so I put the old version back" | caused in CI (`test_update.py`) |
| Damaged database | SQLite check at start | Keeps the file aside, starts a new one | Printed with the file name | caused in CI |
| Damaged voiceprint | It will not load | Keeps it aside, speaker lock off | "run .\run.ps1 -Mode enrol again" | caused in CI |
| Two copies of Jarvis | A file lock | The second one stops | "Jarvis is already running" | caused in CI (`test_runtime_lock.py`) |
| Power cut | Next start | Saves are write-then-rename; SQLite journals; damaged files are kept aside | As above | caused in CI (interrupted save); a real power cut NOT TESTED |

## Soak test

`python -m jarvis.soak --hours 1` pushes one simulated hour of microphone frames and 60 requests through Jarvis and fails on memory growth over 20 MB, a stopped microphone or replies 3 times slower. CI runs 8 parts (`.github/workflows/soak.yml`). It does **not** test real audio devices, Whisper or Gemini for 8 hours: that is NOT TESTED.
