# Jarvis: stable

Jarvis is frozen. The only changes from here are one pull request per bug that you report from real use, each with a new replay test (usually in `tests/test_replay_1223.py`).

Nothing below has been tested on your PC yet. It is tested by replaying the log with a scripted model and a pretend PC.

## Fixed (25 December 08:24 to 08:26)

Not tested on your PC. The under 2 s target is not measured there.

| # | Now | Test in `tests/test_chess_1225.py` |
|---|---|---|
| 1 | A move gets the verdict word and at most one reason of 8 words. Nothing is added later. "Why?" explains | Short |
| 2 | A move that does not fit is checked on a freshly read board, twice. Then "I can't see the latest board.", never "illegal" | StaleBoard |
| 3 | A new move cuts off what he is still saying. While he talks, this PC alone listens for it | OverHisVoice, Cut |

## Fixed (chess round 2, 24 December 20:16 to 20:47)

Before = your `logs/jarvis.log`: the verdict was ready in 0.38 s (median) but the first sound came after 4.5 s (median). **The "under 1 s" target is not measured on your PC yet.**

Why: nothing he reads is played until Google's words for the whole line have been checked, so long verdicts waited longest.

| # | Now | Test in `tests/test_chess_round2.py` |
|---|---|---|
| 1 | "Best", "Good", "Mistake" and the other verdict words are recorded once in the Live voice and played at once. The details are checked and played a sentence at a time. Full text on the subtitles at once. `[voice]` lines in the log time each stage. Chess lines never use the local voice | Voice |
| 2 | Several claims in one sentence are checked one by one, the threat first. He asks when the square you name has another piece | SeveralClaims |
| 3 | A move costing a pawn or more is never "good": "Still winning" or "Inaccuracy" | Wording |
| 4 | "A8 and promote to a queen" is a pawn move | Promotion |

The log did not keep the board, so these tests use a position made up to fit your sentences.

**Limits:** the first start after this update records the words (needs internet). A verdict that needs this PC's second hearing (about 2 s) is still slower than 1 s. A final verdict that is ready after the conversation has closed shows on the subtitles only.

## Speed round 2 (24 December)

Before = your PC's `logs/jarvis.log` and `data/live-stages.csv`. **After has not been measured on your PC.** Seconds after your last transcribed word.

| What | Before (your PC) | Target | After |
|---|---|---|---|
| First sound, chat turn | 4.80, 8.14 | under 1.5 | not measured: depends on Google |
| First sound, turn with a PC tool | 9.80 (answer spoken 10.94) | under 1.5 | "On it." plays as the tool call arrives. That call arrived at 1.16 in the same log |
| Local command | 1.44 to 2.34 (09:16 to 09:20), 1.64 (11:09) | under 1 | about 0.9 expected for open/switch/time (0.5 settle + 0.4 wait), not measured |
| Total per turn and tool round trips | not logged | | new file `data/live-turns.csv`, one line per turn |

Changed:
- "On it." is recorded once in the Live voice (`data/ack-*.pcm`) and played the moment a PC tool is called. The first start after this update records it.
- One `pc_steps` call can now open an app or a site, wait, and type into a window. The prompt tells the model to plan the whole job first.
- When your words look like a PC task, the front window is read ahead. It is thrown away if older than `PC_FRESH_SECONDS`, or if anything was clicked or typed since.
- Google ends your turn after 400 ms of silence (`LIVE_SILENCE_MS`, `LIVE_END_SENSITIVITY`). **A 1 s pause therefore does end the turn at Google.** Jarvis holds the answer until you have been quiet 1.1 s (`LIVE_PAUSE_GRACE`) and drops it if you carry on. Replayed with a scripted model only.
- Thinking is set to the minimum (`LIVE_THINKING`); the log says whether the model took it. Google's docs say the minimum is also the default, so expect no gain.
- An open, switch or time command waits 0.4 s for this PC's second hearing, then goes with Google's words (`LOCAL_EARS_WAIT`). Before it waited as long as that took. Close, delete and send still wait.
- Limit: a job done with `pc_steps` is not learned by muscle memory (it learns only from single tool calls).

Check on the PC: say "game mode off" first (it was still on at 11:12, which blocked screen looks and put Whisper on the CPU). Then ask what is on your screen, give one command with a 1 s pause in the middle, and run `Get-Content data\live-turns.csv -Tail 10`.

## Fixed (slow screen check after clicks and typing, 24 December)

Your log showed the action taking 0.6 to 1.5 s and the check after it 2.3 to 16 s. The check read the whole desktop (about 2.3 to 2.8 s a time on your PC) up to three times for one step.

| Change | Test in `tests/test_pc_quick_check.py` | Check on the PC |
|---|---|---|
| A click or type is first proved by Windows itself (UI Automation: the box's text, the window in front, a tick or selection). Then by the screen picture. The whole screen is read only when neither can tell | test_a_click_windows_can_prove_reads_no_screen, test_an_old_screen_list_never_counts_as_proof | `[pc]` lines in `logs\jarvis.log` say `[checked by ...]` |
| Text over 10 characters is pasted and your clipboard is put back. Typed instead if the app ignores the paste. Never in a password field | test_long_text_is_pasted_and_the_clipboard_comes_back, test_an_app_that_blocks_paste_gets_typed_keys, test_nothing_is_pasted_into_a_password_field | Copy something, ask him to type a long sentence, then paste: you get your own text |
| Enter is pressed only after the box shows the words | test_words_that_changed_on_arrival_are_not_typed_twice_and_enter_is_not_pressed | |

**Speed rule:** `python -m jarvis.pcbench --timing` fails when a typical click or type, check included, takes over 1.5 s. It runs on the GitHub Windows machine for every change to this code.

**Limits:** not measured on your PC. A step Windows cannot prove (some buttons and web pages) still reads the whole screen and is still slow. "The cursor is in that box" proves where the cursor is, not anything else the click did.


## Fixed (speaker lock, 24 December 09:48 to 09:55)

| # | Bug | Replay test in `At0948SpeakerLock` | Check on the PC |
|---|---|---|---|
| 1 | The lock ignored your own follow-ups right after enrol (scores 0.02 to 0.13). It decided on the first second only, counted with a fixed loudness that room hiss on a quiet mic can pass. It now asks again at 2 and 3 s, and measures the room first | test_your_voice_is_not_judged_on_its_first_second, test_room_hiss_lifted_by_the_mic_gain_is_not_judged_as_you, test_someone_else_is_still_kept_out | Set `SPEAKER_VERIFY=1`, talk, then play a YouTube video |
| 2 | "You spoke and nothing from Google for 5 s: reconnecting" for audio the lock had not accepted | test_rejected_audio_is_not_you_speaking | No reconnects while a video plays |
| 3 | Enrol refused "Hey Jarvis, what time is it?" at 1.19 s of speech (needed 1.2, now 0.8) | test_enrol_takes_a_short_question | Run enrol |

**Proven how:** with a synthetic voice and the real speaker model, the same speaker scored 0.16 to 0.22 on the first second and passed at 2 to 3 s; a second speaker stayed at 0.42 or lower. **Not proven:** that this is all that happened on your PC, because no audio from 24 December was kept. After you enrol again, `RecordedVoice` in `tests/test_replay_1223.py` replays your own recordings (kept in `data\enrol-audio`, never committed).

**Limits:** with the lock on, a sentence can reach Google up to 3 s late. A video that never pauses, playing while you talk, is heard as one utterance with you.

## Fixed (logs of 23 and 24 December)

All in [#139](https://github.com/thatoSM/jarvis/pull/139).

The 23 December evening runs used code from before PRs #129 to #138 were pulled (you pulled them on 24 December at 07:30).

| # | Bug | Replay test (class) | Check on the PC |
|---|---|---|---|
| 1 | "Open my YouTube app" opened the website | At0735App | Say it; the app should open |
| 2a | A stale "Opened youtube.com" was printed and remembered for talk it had ignored. The log shows nothing was opened that time. | At0737Background | Play a video near the mic |
| 2b | Talk this PC cannot hear kept the conversation open | At0737Background | Stay quiet near a video; the line should close about 30 s after your last words |
| 2c | "Nothing from Google for 5 s: reconnecting" for background talk | At0737Background | Same |
| 3 | Quiet mic: the advice did not say which setting | At0733QuietMic | Shown and said once at start |
| 4a | alt+f4 "did not finish in 25 seconds": the yes/no question was still waiting (already fixed by #132) | At1750PcControl | |
| 4b | Waiting for a window behind another one (mostly fixed by #136; now it is brought to the front first) | At1750PcControl | |
| 4c | A click that opened a video was reported FAILED | At1750PcControl | |

**Limit of 2b and 2c:** they depend on this PC not hearing words. A video that the mic picks up clearly still counts as speech, because nothing checks whose voice it is (when the speaker lock is off: `SPEAKER_VERIFY=0`).

## Fixed (log of 23 December)

| # | Bug | PR | Replay test (class) | Check on the PC |
|---|---|---|---|---|
| gate | Real conversations turned into replays | [#129](https://github.com/thatoSM/jarvis/pull/129) | At1057, At1231, At1546, At1725, At1748 | |
| 1 | "yes"/"no" said while the question was read was ignored | [#130](https://github.com/thatoSM/jarvis/pull/130) | YesWhileHeReads | Answer over the question, on speakers |
| 2 | Only 5 s to answer; a quiet "yes" missed | [#131](https://github.com/thatoSM/jarvis/pull/131) | QuietLateYes | Say a soft "yes" after 7 s |
| 3 | Waiting for your answer timed the job out | [#132](https://github.com/thatoSM/jarvis/pull/132) | SlowYes | Answer after 8 s |
| 4 | Claimed an action with no tool call | [#133](https://github.com/thatoSM/jarvis/pull/133) | ClaimedWithNoTool | Say "do it again" |
| 5 | Answered noise written as Swahili/French | [#134](https://github.com/thatoSM/jarvis/pull/134) | NoiseStaysSilent | Leave him listening near a TV or fan |
| 6 | Read a refusal's internal note aloud | [#135](https://github.com/thatoSM/jarvis/pull/135) | RefusalText | Ask him to remember a new name |
| 7 | Waiting for a window failed with another in front | [#136](https://github.com/thatoSM/jarvis/pull/136) | WaitWithAnotherWindowInFront | Open Notepad, click elsewhere |
| 8 | Could not find the Notepad tab he had typed in | [#137](https://github.com/thatoSM/jarvis/pull/137) | NotepadTabHeMade | New tab, type, "close the Untitled tab" |

## Not done

- **The 15:09 conversation has no replay.** Your PC went offline before it was read.
- **Older reported bugs: not checked against the log for the same reason, so not changed.** Cut off mid-reply; the offline voice cutting in over the Live voice; one answer repeated 3 times; needing "hey jarvis" 2-3 times; test modes leaving apps open. This does not mean they are fixed. If one happens again, report it.

## Known limits

- Quiet "yes": measured with a synthetic voice only.
- Barge-in over speakers depends on your speaker volume and mic.
- Claim check (#133): it matches known wordings, so a new wording can slip through.
- Notepad tabs (#137): never run against real Windows Notepad. Only tabs opened or filled since Jarvis started are remembered.

## Update your PC

```powershell
cd "$HOME\projects\jarvis"
git pull
.\setup.ps1
.\run.ps1 -Mode wake
```
