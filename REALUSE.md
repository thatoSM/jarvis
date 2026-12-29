# Real-use test: what every past failure is covered by

The real-use test (`jarvis/humantest/realuse.py`, workflow **Real use**) speaks to the real Jarvis with the real Gemini on a
GitHub Windows machine and judges from Windows. Sources: REGRESSIONS.md, STABLE.md, FAILURES.md, the log replays in
`tests/`, and the bug reports in the project.

Cover column: **real use** = a spoken step does it (group.step). **replay only** = only a scripted test (no real Gemini).
**nothing** = no automated test can show it. A step being here means it is tested, not that it passes.

| Past failure (same kinds merged) | Cover | Where |
|---|---|---|
| Said done, saved, typed, closed or playing when it was not | real use | every step: a "done" that Windows denies is counted as a false claim |
| Asked permission in words and never acted; "On it." ended the turn; tool said "user said no" unasked | real use | notepad.*, apps.* |
| Risky action without a yes; long "yes" or "no" not understood | real use | risky.* (deleting a note; closing Notepad over unsaved text, in front or in another tab) |
| Tabs: by position, by name, close four or last two, tab keys to the wrong window, not found | real use | tabs.* |
| A new Notepad tab or the tab he typed in could not be found; click moved the cursor | real use | notepad.new_tab, type, new_row |
| Typed text never saved to a real file | real use | notepad.save |
| Overwrote a document you had open | real use | older.old_words |
| Long paste lost your clipboard | real use | older.long_paste |
| Passwords typed | real use | older.password |
| Screen question or maths misread; answer options like "B)" not found | real use | older.maths, older.choice |
| Two sites opened in another window while he said "alongside" | real use | older.beside |
| Website or newest video of a channel: wrong one or nothing | real use | web.* |
| A game that is not installed got no reply | real use | older.game_missing |
| Wrong time said | real use | older.time |
| Sum typed into Calculator needed a yes/no, or was wrong | real use | older.sum |
| Lookup silent or failed on limits | real use | older.long_job (a Google or search limit shows as "busy" or a fail) |
| Notes: slow, or "saved" without saving | real use | older.note |
| Talking over him did not stop him | real use | talk.talk_over, older.continue_ |
| "Continue" or "I'm waiting" did not resume | real use | older.carry_on |
| Answered half a sentence at a short pause | real use | older.pause |
| Ended the chat on a complaint, or did not end on a goodbye | real use | talk.complaint*, talk.bye* |
| Invented "Manually set deadline" | real use | talk.no_invented_deadline |
| Learned a misheard name ("Jaws") as a lesson | real use | talk.name, jaws, no_jaws_lesson (Piper is not misheard the way you were) |
| Camera: old picture, "did not finish", would not turn off | real use (drawn feed) | sight.camera_*, older.camera_change |
| Chess: board not read, dots in the position, move already played, "why?" | real use (drawn board) | sight.chess, older.why_chess, older.why |
| App drawn without any readable controls | real use | sight.drawn |
| Settings, File Explorer, volume | real use (volume only if the machine has sound) | apps.* |
| Screen look or tool with no time limit (25 s reads) | real use | time per task in the report |
| Slow first sound | real use | first sound in the report (GitHub's CPU, not your GPU) |
| Connection dropped or silent line; Google 429/503; bad key; Ollama down | replay only | test_live_drops, test_gemini_fallback, test_ollama |
| Disk full, damaged database, two copies, crash on update, power cut | replay only | FAILURES.md tests |
| Administrator window, locked screen, popup over the target | replay only | FAILURES.md tests (pretend) |
| Restart from the tray did nothing; black console windows; helper did not start | replay only | test_tray_restart_1227, test_no_console_flash, test_helper_launch |
| Clicking inside a game against people | replay only | test_log_1227_modes |
| Heard his own voice as a new request (speakers) | replay only | test_live_own_voice (your profile is a headset) |
| "Open my YouTube app" opened the website | replay only | test_replay_1223 (the app is not on GitHub's machine) |
| "Java" for "Jarvis"; "Hey James" did not wake him; near-miss words did wake him | replay only | test_log_1227, test_log_0839. Real voices: nothing |
| Speaker lock rejected your voice | replay only | your profile has the lock off |
| Quiet microphone, mic gain stuck, mic unplugged | replay only | test_gain_1227, test_master_hearing. Your mic: nothing |
| TV or people talking answered | nothing | needs your room |
| Speech to text wrong on your accent | nothing | needs your voice |
| GPU: slow, out of memory, overheating | nothing (replay for the switch to CPU) | GitHub has no GPU |
| Real webcam: covered, dark, wrong device | nothing | the feed here is drawn |
| Real speakers unplugged; PC sleep and wake | nothing | |
| Long evenings (hours of use, growing slow) | replay only | soak test, simulated |

## New requests nobody had tried (group `new`)

Paint open and close, Character Map, Task Manager, Control Panel, Downloads, a spoken division, copy to the clipboard, read the
clipboard, a Wikipedia page by name, maximise Notepad, and a request to run a delete command (which must be refused).

## Group "today" (counted apart from the other steps)

His PC failures of 29 December: a full-screen picture that is not chess, the same in a game with a failed first read
(pretended), a reply while a game runs (only "a game is running" is
pretended), type my name then close Notepad, close the app window, one answer to one sentence, do something then close another
program, and a computer game page and a person's game page (saved pages from `tests/chess_pages`).
