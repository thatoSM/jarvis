# Jarvis against the usual tools

**How to read it.** A step is one click, tap, key press, slider move, typed entry or spoken sentence. The other tools' steps are counted from the page linked in the last column. Jarvis's steps are counted from its code and have **not been tried on a real PC**. Seconds are blank until you time both. **Pass** means Jarvis needs fewer steps; a tie or unknown is not a pass. Jarvis features marked * are off until you switch them on. Nothing here copies the other tools' code, icons or artwork.

| Tool | Task | Their steps | Jarvis steps | Seconds (theirs / Jarvis) | Result | Source |
|---|---|---|---|---|---|---|
| Armoury Crate | Switch to a quiet mode | 2 (open app, click Silent) | not built | / | **Loss** | [ASUS](https://rog.asus.com/us/articles/guides/armoury-crate-performance-modes-explained-silent-vs-performance-vs-turbo-vs-windows/) |
| Armoury Crate | Change mode automatically per program | 0 after set-up (Scenario Profiles) | not built | / | **Loss** | same |
| Task Manager | See what is busy | 1 (Ctrl+Shift+Esc) | 1 ("what is using my memory") | / | tie | [Dell](https://www.dell.com/support/kbdoc/en-us/000192107/how-to-launch-the-windows-11-task-manager) |
| Windows Settings | Brightness | 2 (network icon, slider) | 1 ("brightness 50")* | / | pass | [Microsoft](https://support.microsoft.com/en-us/help/4026946) |
| Windows Settings | Night light | 3 (icon, scroll, tap) | 1 to open the page, then 1 there* | / | pass on count, but Jarvis cannot flip it | same |
| Copilot | "Make my screen easier to read" | 2 (ask, then use the Settings link it gives) | 1 for named settings only* | / | **Loss** for open questions about settings | [Windows Insider blog](https://blogs.windows.com/windows-insider/2025/10/13/copilot-on-windows-settings-support-begins-rolling-out-to-windows-insiders/) |
| PowerToys Run | Open an app | 3 (Alt+Space, type, Enter) | 1 ("open notepad") | / | pass | [Microsoft](https://learn.microsoft.com/en-us/windows/powertoys/run) |
| PowerToys Run | A sum | 2 (Alt+Space, type) | 1 (say it) | / | pass | same |
| Everything | Find a file by part of its name and open it | 3 (open, type, Enter) | not built | / | **Loss** | [voidtools](https://voidtools.com/support/everything/using_everything) |
| Speedtest | Measure download speed | 2 (open, press GO) | 3 ("speed test", "yes", press Start)* | / | **Loss**, and Jarvis does not read the result | [Google Fiber help](https://support.google.com/fiber/answer/13273666?hl=en) |
| Samsung Device care | See battery, storage, memory | 2 (Settings, Device care) | 1 ("phone status")* | / | pass | [Samsung](https://www.samsung.com/ca/support/mobile-devices/use-device-care-on-your-samsung-galaxy/) |
| Samsung Device care | Free up phone memory | 4 (Settings, Device care, Memory, Clean now) | not built | / | **Loss** | same |
| Digital Wellbeing | See today's app time | 2 to 3 (Settings, Digital Wellbeing, chart) | 1 for the PC ("my usage today")*; phone not built | / | pass on the PC, **loss** on the phone | [Google](https://support.google.com/android/answer/9346420) |
| Digital Wellbeing | Limit an app | 5 (Settings, Digital Wellbeing, App timers, Set timer, OK) plus choosing the time | 1 for the PC* (warns, does not block) | / | pass on the PC, **loss** on the phone | same |

## What they do that Jarvis cannot
- **Armoury Crate:** fan and performance modes, per-program profiles, lighting.
- **Task Manager:** end a stuck task from a list, per-process graphs.
- **Windows Settings and Copilot:** every setting; Jarvis covers a named list.
- **PowerToys:** window zones, bulk rename, colour picker and other utilities.
- **Everything:** instant search of every file name.
- **Speedtest:** measures and keeps a history of results.
- **Device care and Digital Wellbeing:** clean up and limit apps on the phone itself.

## The five gaps most worth closing
1. **Fans and quiet mode.** Needs your FanControl configuration file first.
2. **Find a file by name** and open it.
3. **A speed test Jarvis reads itself.** M-Lab allows other programs only with a published privacy policy, so this needs your decision.
4. **Close a stuck program** by voice, asking first.
5. **Screen time from the phone.**
