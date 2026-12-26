# Real failures and the test that replays each one

Rules:

1. No pull request merges unless the whole set passes (`python -m unittest discover tests`, which CI runs).
2. Every new bug gets a replay test first. It must fail on the old code. Then comes the fix.

| What went wrong on the PC | Replay test |
|---|---|
| 08:39 a "solve" request cut the Live answer and said it could not see the screen | test_log_0839 |
| 08:40 he stopped himself on "I'm Jarvis, here..." | test_log_0839 |
| 08:40 "continue" / "I'm waiting" did not restart the sentence | test_log_0839 |
| 08:41 "Hey James", "Hey Charles", "Hey Chavis" did not wake him | test_log_0839 |
| 09:59 the one try to resume Live failed ("already connected") and he gave up | test_live_drops |
| 09:58 Google sent nothing for 70 s while you spoke | test_live_drops |
| 09:59 "hey Jarvis" in a quiet Live line only set the stop flag | test_live_drops |
| One-frame wake scores of 0.90 and 0.62 were ignored | test_live_drops |
| A full-screen window counted as a game and Whisper shrank | test_live_drops |
| 11:30 and 11:53 "On it." ended the turn and the running tool said "The user said no" without asking | test_log_1153 |
| 11:55 yes/no for typing in Calculator and the Windows search bar | test_log_1153 |
| "Open League of Legends game" got no reply at all | test_log_1153 |
| 12:02 "close four tabs": none closed, the same answer four times | test_log_1153 |
| Show-me mode really clicked when OVERLAY=0 | test_log_1153 |
| KeyError 'pc_read_screen' | test_pc_bugs |
| Screen answer options labelled "B)" gave "no match" | test_pc_bugs |
| Tab keys went to the wrong window | test_pc_bugs |
| Notes search took 32 s | test_notes_rag |
| Screen and task tests passed on any reply; checkall hid the reason | test_honest_checks |
| Screen answers were slow; mic judged before the gain | test_screen_speed_and_mic |
| He heard his own voice as a new request | test_live_own_voice |
| 24 Dec 21:45, 21:47: a lookup was silent for over 6 s | test_replay_1224c |
| 24 Dec 21:48: two sites opened in another window and he said they were alongside the page | test_replay_1224c |
| Barge-in and self-test failures from real logs | test_real_barge_log, test_real_selftest_log |
| An old action was replayed from history | test_replayed_history |
| Gemini failed and he stayed silent or pretended | test_gemini_fallback, test_gemini_failure_honesty |
| Helper did not start; black windows flashed; a crash in the window thread | test_helper_launch, test_no_console_flash, test_tkhost |
| Maths question misread from the screen | test_screen_read |
| Short "yes" missed; stop not heard over loud speakers | test_master_hearing_failures, test_stop_everywhere |
| Follow-up window overlapped speech; other log fixes | test_followup_overlap, test_log_fixes |
| PC helper errors | test_pc_helper_errors |
| realtest run 1: lists sent as text, tabs not found, sums clicked, false "done", search opening web pages, League, double answers | test_realtest_run1 |
| realtest -Failed: the screen backup never ran, old tabs came back, four closed tabs read as a false claim, search box not read back | test_realtest_run1 |
| 22 Dec 16:19, on PC: Notepad typing clicked a position first and failed; the offline voice finished a cut answer; a tool plan was said aloud; a finished search logged as FAILED | test_realtest_run1 |
| 22 Dec, realtest on PC: Edge sync notice over the test page; wrong time said; mspaint not found; screen coordinates and plans said aloud; YouTube opened in silence; a handshake timeout and an outage made a pass impossible | test_realtest_run1 |
| realtest on #104: the Google tab counted as still open in Chrome's window title; "Google" heard as "Bugle"; a wrong range said aloud | test_realtest_104 |
| realtest on #117: asked permission in words and never clicked; screen positions in the answer; tried other ways after win+r was refused; PC helper not up after a cold start; a dropped connection could lose what was already heard | test_permission_and_refusal, test_voice_scenarios |
| 23 Dec, real conversations (10:57, 12:31, 15:46, 17:25, 17:48): heard words -> tool calls and what you heard | test_replay_1223 |
| Success judged from the wording of a tool's sentence; typed and offline answers never checked; a finished turn with nothing in it was silence | test_result_status |

Whole conversations of 10 or more turns: `tests/test_conversations.py`. The model in them is scripted.

## Not covered by a replay test

These need a real voice, room or model, so no test can prove them. They are still **unmet** (see HUMANTEST.md):

- Words that only sound like "Jarvis" still wake him 2 or 3 times in 8.
- TV speech is answered 1 to 3 times.
- Speech to text gets 6 to 7% of words wrong (target under 5%).

## Record a new failure

Put `RECORD_FAILURES=1` in `.env`. When something goes wrong, tell him so in any words. The last 30 seconds of sound and log are
saved in `data\failures\` on your PC only. Git ignores it, nothing uploads it, and it is deleted after 30 days.
"Delete my logs" removes it at once.

## Features removed because another one already did the job

| Removed | Kept |
|---|---|
| Helium model for hard questions | the normal Gemini model |
| Local vision model (moondream) for "what's on my screen" | screen reading with Gemini |
| Wikipedia tool | web search |

Both stop listeners stay: one hears "hey jarvis", the other catches "stop" as a word. They do different jobs.
