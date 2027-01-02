"""Replay of 2 January, offline: 15:47, 16:33 and the ready requests, as cases with fake windows and a scripted model.

    python tests/replay_jan2.py

One number. It is not the sessions played back: each case is one fault or one request, and what only a real model or a real
PC can show is listed as not covered."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

CASES = """
test_lost_no.LostNo.test_thank_you_three_times_is_no_answer
test_lost_no.LostNo.test_thanks_alone_is_never_a_yes
test_lost_no.LostNo.test_a_no_before_the_recording
test_lost_no.LostNo.test_a_no_inside_the_recording
test_lost_no.LostNo.test_a_no_after_it_while_the_judge_thinks
test_lost_no.LostNo.test_another_window_than_the_one_asked_about_voids_the_yes
test_lost_no.LostNo.test_a_question_nobody_could_hear_has_no_yes
test_log_0102.TheSameCloseTwice.test_the_first_result_stands
test_log_0102.AnotherAlphabet.test_this_pcs_words_are_used
test_log_0102.HisOwnApp.test_he_knows_what_down_and_up_are_and_looks_first
test_no_silent.OneStep.test_open_x_proven_is_said_at_once
test_no_silent.TheNameIsNeverACommand.test_nothing_opens
test_league.TheLeaguePlayButton.test_the_launcher_this_request_started_is_part_of_the_job
test_league.TheLeaguePlayButton.test_a_control_you_name_that_only_one_window_has
test_league.TheLeaguePlayButton.test_an_explanation_does_not_stop_the_plan
test_evidence.Calculator.test_a_comma_pc_display_is_read_right
test_evidence.Handles.test_a_window_keeps_its_place_when_its_title_changes
test_evidence.Planner.test_a_correction_is_not_a_wait
test_evidence.Planner.test_the_wikipedia_sentence_is_understood
test_evidence.OneRefusalIsNotTheEnd.test_only_some_refusals_end_a_job
test_evidence.NoSuchApp.test_it_is_said_as_it_is
test_evidence.SpareModels.test_a_503_is_tried_once_more_and_the_spare_follows_groq
test_speaker.OnlyWhatIsReallyOpen.test_a_window_still_open_stops_the_sentence
test_job_end.Checked.test_the_question_at_the_end_is_answered
test_job_end.Except.test_one_goal_called_everything
test_job_end.Except.test_one_goal_per_window_and_jarvis_is_never_closed
test_job_end.Except.test_unsaved_notepad_is_asked_last_and_a_no_keeps_it
test_job_end.Beside.test_two_windows_are_placed_and_proven
test_job_end.Beside.test_a_page_stays_proven_with_notepad_in_front
test_look_up.EveryAction.test_described_arguments_fit_the_real_function
test_look_up.Search.test_a_snippet_without_the_answer_is_opened
""".split()

NOT_COVERED = "time, a sum, goodbye, the maths page, the division, 'two requests ago' (real model or real PC only)"


def main() -> int:
    sys.argv[0] = "python -m unittest"  # config.UNDER_TEST reads it
    loader, failed = unittest.TestLoader(), []
    loader.loadTestsFromName("test_000_reset")  # every case starts from the same clean state
    import reset_state  # noqa: F401
    for case in CASES:
        result = unittest.TestResult()
        loader.loadTestsFromName(case).run(result)
        if not result.wasSuccessful() or not result.testsRun:
            failed.append(case)
    for case in failed:
        print(f"FAIL {case}")
    print(f"Replay: {len(CASES) - len(failed)} of {len(CASES)} pass. Not covered: {NOT_COVERED}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
