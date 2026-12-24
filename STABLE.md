# Jarvis: stable

Jarvis is frozen. The only changes from here are one pull request per bug that you report from real use, each with a new replay test (usually in `tests/test_replay_1223.py`).

Nothing below has been tested on your PC yet. It is tested by replaying the log with a scripted model and a pretend PC.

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

**Limit of 2b and 2c:** they depend on this PC not hearing words. A video that the mic picks up clearly still counts as speech, because nothing checks whose voice it is (the speaker lock is off: `SPEAKER_VERIFY=0`).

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
