# Jarvis against the usual tools

**How to read it.** A step is one click, tap, key press, slider move, typed entry or spoken sentence. The other tools' steps are counted from the page linked in the last column. Jarvis's steps are counted from its code and have **not been tried on a real PC**. Seconds are blank until you time both. **Pass** means Jarvis needs fewer steps; a tie or unknown is not a pass. Jarvis features marked * are off until you switch them on. Nothing here copies the other tools' code, icons or artwork.

| Tool | Task | Their steps | Jarvis steps | Seconds (theirs / Jarvis) | Result | Source |
|---|---|---|---|---|---|---|
| Armoury Crate | Switch to a quiet mode | 2 (open app, click Silent) | 1 ("make the fans quiet", needs a saved FanControl configuration) | / | pass | [ASUS](https://rog.asus.com/us/articles/guides/armoury-crate-performance-modes-explained-silent-vs-performance-vs-turbo-vs-windows/) |
| Armoury Crate | Change mode automatically per program | 0 after set-up (Scenario Profiles) | not built | / | **Loss** | same |
| Task Manager | See what is busy | 1 (Ctrl+Shift+Esc) | 1 ("what is using my memory") | / | tie | [Dell](https://www.dell.com/support/kbdoc/en-us/000192107/how-to-launch-the-windows-11-task-manager) |
| Windows Settings | Brightness | 2 (network icon, slider) | 1 ("brightness 50")* | / | pass | [Microsoft](https://support.microsoft.com/en-us/help/4026946) |
| Windows Settings | Night light | 3 (icon, scroll, tap) | 1 to open the page, then 1 there* | / | pass on count, but Jarvis cannot flip it | same |
| Copilot | "Make my screen easier to read" | 2 (ask, then use the Settings link it gives) | 1 for named settings only* | / | **Loss** for open questions about settings | [Windows Insider blog](https://blogs.windows.com/windows-insider/2025/10/13/copilot-on-windows-settings-support-begins-rolling-out-to-windows-insiders/) |
| PowerToys Run | Open an app | 3 (Alt+Space, type, Enter) | 1 ("open notepad") | / | pass | [Microsoft](https://learn.microsoft.com/en-us/windows/powertoys/run) |
| PowerToys Run | A sum | 2 (Alt+Space, type) | 1 (say it) | / | pass | same |
| Everything | Find a file by part of its name and open it | 3 (open, type, Enter) | 1 ("open my physics notes")* | / | pass | [voidtools](https://voidtools.com/support/everything/using_everything) |
| Speedtest | Measure download speed | 2 (open, press GO) | 1 ("speed test", he reads the number) | / | pass (no history, no upload) | [Google Fiber help](https://support.google.com/fiber/answer/13273666?hl=en) |
| Samsung Device care | See battery, storage, memory | 2 (Settings, Device care) | 1 ("phone status")* | / | pass | [Samsung](https://www.samsung.com/ca/support/mobile-devices/use-device-care-on-your-samsung-galaxy/) |
| Samsung Device care | Free up phone memory | 4 (Settings, Device care, Memory, Clean now) | not built | / | **Loss** | same |
| Digital Wellbeing | See today's app time | 2 to 3 (Settings, Digital Wellbeing, chart) | 1 for the PC ("my usage today")*; phone not built | / | pass on the PC, **loss** on the phone | [Google](https://support.google.com/android/answer/9346420) |
| Digital Wellbeing | Limit an app | 5 (Settings, Digital Wellbeing, App timers, Set timer, OK) plus choosing the time | 1 for the PC* (warns, does not block) | / | pass on the PC, **loss** on the phone | same |

## What they do that Jarvis cannot
- **Armoury Crate:** performance modes, per-program profiles, lighting.
- **Task Manager:** end a stuck task from a list, per-process graphs.
- **PowerToys:** window zones, bulk rename, colour picker and other utilities.
- **Everything:** instant search of every file name on every disk. Jarvis looks through your own folders for up to 3 seconds.
- **Speedtest:** measures and keeps a history of results.
- **Device care and Digital Wellbeing:** clean up and limit apps on the phone itself.

## The two gaps most worth closing
1. **Close a stuck program** by voice, asking first.
2. **Screen time from the phone.**

# Jarvis against open-source assistants
What each one does that Jarvis did not, and what was decided. Rule: free, works offline where possible, never slows the voice. Licences are from the linked pages. No code was copied from any of them.

| Project | Licence | Feature | Jarvis |
|---|---|---|---|
| [Everything / ES](https://github.com/voidtools/ES), [Flow Launcher](https://github.com/Flow-Launcher/Flow.Launcher) | MIT, MIT | Find a file by name | **Built** (`find_file`, `open_file`): offline, names only, secret files left out, programs never started |
| [OVOS alerts](https://pypi.org/project/ovos-skill-alerts/) | BSD-3-Clause | Reminders at a clock time, daily or weekly, and a list of what you missed | **Built** (`set_timer` with `at` and `every`): kept through a restart, missed ones are said at start-up |
| [LiveKit / WebRTC](https://github.com/livekit/python-sdks) | Apache-2.0 | Talk over the assistant without it hearing itself | **Built** (`jarvis/echo.py`) |
| [Pipecat Smart Turn v3.2](https://github.com/pipecat-ai/smart-turn) | BSD-2-Clause | Hears from the sound of your voice whether you have finished | **Tested, not used.** On 4 synthetic voices it knew 66 of 72 finished sentences, but called 23 of 36 cut-off and 19 of 40 trailing-off ones finished too. Jarvis would have cut you off. Real voices may do better |
| [Handy](https://github.com/cjpais/Handy) | MIT | Dictate into any app, offline | Had it ("start voice typing") |
| [Home Assistant Assist](https://home-assistant.io/blog/2025/06/25/voice-chapter-10) | Apache-2.0 | Go on talking without the wake word, timers, play media | Had it. House devices: not built, none are set up |
| [Microsoft UFO](https://github.com/microsoft/UFO) | MIT | Uses an app's own controls before the mouse; learns from past runs | Had the first; learning is its own branch |
| [Agent S](https://github.com/simular-ai/Agent-S) | Apache-2.0 | Works any app from pictures of the screen | Had it (by control name, which is faster). Pictures of every step: not built, too slow for a voice answer |
| [Leon](https://github.com/leon-ai/leon) | MIT | Skills others can add | **Built** (plugins with declared permissions and your yes; a guard, not a sandbox) |
| [Open Interpreter](https://pypi.org/project/open-interpreter) | AGPL | Writes and runs its own code | Not built on purpose: Jarvis may only use a fixed list of tools, never a raw command line |

# Jarvis against Mark 57
[Mark 57 (Mark LVII) by FatihMakes](https://github.com/FatihMakes/Mark-LVII). Its licence is **CC BY-NC 4.0** (credit required, no commercial use). Jarvis is GPL-3.0, which cannot take in code with a no-commercial-use limit, so **no code, text or artwork was copied**. The author's own repository could not be opened from where this was written: the feature list comes from the readme of a [public copy](https://github.com/IlhomjonR/jarvis-uzbek), whose code was not read. So "has it" below means "its readme says so".

| Mark 57 | Jarvis |
|---|---|
| Long tasks in the background that resume after a restart | **Built** (`jarvis/jobs.py`). Read-only web jobs; a cut-off job starts again from the beginning, not from its last step |
| Deep research that checks quotes against saved pages | **Built**: up to 10 minutes, numbered sources, numbers that point nowhere removed, quotes not found in the pages marked. Web pages only, no PDFs |
| Scheduled briefings and routines | **Built**: "every morning, open X and tell me Y" |
| News watches that speak by themselves | **Built** (`jarvis/news.py`): Google News RSS and GDELT, no key; one line only for a new story on two or more sites; cited list on the app's screen. Not tried against the live feeds or on a PC |
| Check-ins that start by themselves | A routine can do it at a set time. Unprompted chat: not built |
| Quiet hours | **Built** (`jarvis/quiet.py`): "quiet after 23:00", "do not disturb" (also in the tray), and by itself in calls and full-screen games. Replies show as text; only reminders you marked urgent are heard. Not yet tried on a real PC |
| Agents you define in Markdown files | Not built |
| Plugins: drop a .py file into a folder | **Built** (`jarvis/plugins.py`): a manifest with permissions, one yes before a plugin is turned on, undeclared access refused, two examples. A guard, not a sandbox. Not tried on a real PC |
| Many model providers (LM Studio, vLLM, OpenAI, OpenRouter and more) | Gemini and Ollama only. Groq is being added separately. The others are paid or repeat Ollama |
| Voices in about 50 languages | English voices only |
| Phone dashboard by QR code | Had a phone page (off until you switch it on) |
| Messaging (sending messages for you) | No own tool; Jarvis can do it through the app's window and asks before sending |
| Clipboard tools | **Built** (`jarvis/cliphistory.py`): summarise, translate, fix or explain what you copied, and ask what you copied earlier (kept one day on this PC). Password-manager, `.env` and key-like copies are not stored or read. Text only |
| Live theming, 3-D reactor HUD | **Built** (`jarvis/app`): a reactor that moves with both voices, panels that slide in only when needed, a calm setting. One colour theme, no live theming. 60 fps not measured on a PC |
| Undo for file and settings actions | Partly: undo for some actions |
| Live voice, avatar, wake word, push-to-talk, memory, asking before what cannot be undone, start with Windows | Had them |
