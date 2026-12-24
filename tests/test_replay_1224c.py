"""Gate: moments from logs\\jarvis.log of 24 December, 21:45-21:48 (the log's words and tool calls; this repository is public).

"On it." is only for a job that will not answer in time, a long job gets one update, and "next to" means the same window."""
import asyncio
import time
import types
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import replay  # fakes first
from jarvis import checkpoint, config, confirm, intent, live, stopflag
from jarvis import result as res
from jarvis.browser import engine
from jarvis.tools import apps

CLIP = b"\x07\x07" * 2400
UPDATE = b"\x08\x08" * 2400
ANSWER = b"\x03\x03" * 100
LOOKUP = "Go to Wikipedia, search for Table Mountain, and tell me how high it is."
NEXT_TO = "Can you YouTube and TikTok right next to the table mountain Wikipedia search?"


def patch(test, obj, name, value):
    p = mock.patch.object(obj, name, value)
    p.start()
    test.addCleanup(p.stop)


class Base(unittest.TestCase):
    def rig(self):
        r = replay.Replay(self)
        r.s.ack_clip = CLIP
        r.s.update_clips = {line: UPDATE for line in (*live.UPDATES.values(), live.UPDATE_OTHER)}
        return r

    def heard(self, r, words):
        r.recv(said=words)
        r.c.last_voice_at = r.t
        r.settle(0.6)  # no local command matches

    def due(self, r, seconds):
        r.t += seconds
        r.s._hold_due(r.c, r.p, r.t, r.lines.append)


class OnItAt2145(Base):
    def test_a_lookup_you_finished_asking_for_gets_it_before_any_tool_call(self):
        r = self.rig()
        self.heard(r, LOOKUP)
        self.due(r, 0.2)
        self.assertEqual(r.p.queue, [], "you may only have paused")
        self.due(r, 0.6)
        self.assertEqual(r.p.queue, [CLIP])
        r.fake("web_lookup", "Table Mountain is 1,084.6 metres high.")
        r.calls("web_lookup", site="wikipedia", search="Table Mountain", question=LOOKUP)
        self.assertEqual(r.p.queue, [CLIP], "once per request")

    def test_his_answer_follows_it_and_is_not_cut(self):
        r = self.rig()
        self.heard(r, LOOKUP)
        r.fake("web_lookup", "Table Mountain is 1,084.6 metres high.")
        r.calls("web_lookup", site="wikipedia", search="Table Mountain", question=LOOKUP)
        r.recv(text="It is 1,084.6 metres.", data=ANSWER)
        r.recv(turn_complete=True)
        self.assertEqual(r.p.queue, [CLIP, ANSWER])
        self.assertEqual(r.p.cleared, 0)

    def test_never_for_chat_or_an_app_or_an_answer_in_time(self):
        r = self.rig()
        self.heard(r, "Hey, how are you today?")
        self.due(r, 5)
        self.assertEqual(r.p.queue, [])
        r = self.rig()
        r.fake("open_app", "Opened.")
        self.heard(r, "Open Notepad")
        r.calls("open_app", app_name="Notepad")
        self.due(r, 5)
        self.assertNotIn(CLIP, r.p.queue)
        r = self.rig()
        self.heard(r, LOOKUP)
        r.recv(text="It is 1,084.6 metres.", data=ANSWER)
        self.due(r, 5)  # still waiting for you to go quiet: it is there, so no On it
        self.assertNotIn(CLIP, r.p.queue)
        r.s._flush_waiting(r.c, r.p, r.lines.append)
        self.assertEqual(r.p.queue, [ANSWER])

    def test_his_own_on_it_is_never_heard(self):
        r = self.rig()
        self.heard(r, "Open Notepad")
        r.recv(text="On it.", data=b"\x01\x01" * 100)
        r.recv(data=b"\x01\x01" * 100)  # the rest of it
        r.recv(turn_complete=True)
        self.assertEqual(r.p.queue, [])

    def test_another_tool_that_is_still_running_gets_it_after_a_second_and_a_half(self):
        r = self.rig()
        self.heard(r, "Click the blue button")
        r.c.request = r.s._request_for_call(r.c)
        r.c.acting, r.c.tools_active = {"pc_click"}, 1
        self.due(r, 0.5)
        self.assertEqual(r.p.queue, [])
        self.due(r, 0.6)
        self.assertEqual(r.p.queue, [CLIP])


class UpdateAfterTenSeconds(Base):
    def running(self, tool):
        r = self.rig()
        self.heard(r, LOOKUP)
        r.c.request = r.s._request_for_call(r.c)
        r.c.acting, r.c.tools_active, r.c.running_tool = {tool}, 1, tool
        return r

    def update(self, r, seconds):
        r.t += seconds
        r.s._update_due(r.c, r.t, r.lines.append)

    def test_one_true_update_and_only_one(self):
        r = self.running("web_lookup")
        self.update(r, 8)
        self.assertEqual(r.p.queue, [])
        self.update(r, 2)
        self.update(r, 10)
        self.assertEqual(r.p.queue, [UPDATE])
        self.assertIn("Jarvis: Still reading the page.", r.lines)

    def test_none_when_the_job_has_ended(self):
        r = self.running("web_lookup")
        r.c.tools_active = 0
        self.update(r, 20)
        self.assertEqual(r.p.queue, [])


class NextToAt2148(Base):
    """The Table Mountain page was in Jarvis's own window; YouTube and TikTok opened in the normal browser."""

    def window(self, *pages):
        class Tab:
            def __init__(self, url="about:blank", title=""):
                self.url, self.name = url, title

            def title(self):
                return self.name

            def goto(self, url, **kw):
                self.url, self.name = url, url

            def is_closed(self):
                return False

            def bring_to_front(self):
                pass

        tabs = [Tab(url, title) for url, title in pages]
        context = NS(pages=tabs)
        context.new_page = lambda: tabs.append(Tab()) or tabs[-1]
        patch(self, engine, "_sessions", {"visible": NS(closed=False, context=context, beside=[])})
        patch(self, engine, "_thread", True)
        patch(self, engine, "run", lambda fn, timeout=60: fn())
        self.outside = []
        patch(self, apps.webbrowser, "open", lambda url: self.outside.append(url) or True)
        patch(self, apps.actionlog, "record", lambda *a, **k: None)
        return tabs

    def ask(self, words, url):
        intent.set_user_text(words)
        self.addCleanup(intent.set_user_text, None)
        return apps.open_website(url)

    def test_both_open_in_the_window_with_that_page(self):
        tabs = self.window(("https://en.wikipedia.org/wiki/Table_Mountain", "Table Mountain - Wikipedia"))
        for url in ("https://youtube.com", "https://tiktok.com"):
            self.assertIn("same window", self.ask(NEXT_TO, url))
        self.assertEqual([t.url for t in tabs[1:]], ["https://youtube.com", "https://tiktok.com"])
        self.assertEqual(self.outside, [])

    def test_a_page_the_window_does_not_hold_is_not_called_next_to(self):
        self.window(("https://pypi.org/", "PyPI"))
        said = self.ask(NEXT_TO, "https://youtube.com")
        self.assertEqual(self.outside, ["https://youtube.com"])
        self.assertIn("never say alongside", said)
        self.assertTrue(confirm.current().apart)

    def test_the_false_sentence_is_not_said(self):
        request = replay.live.Request(NEXT_TO)
        request.apart = True
        said = "I've opened YouTube and TikTok in your browser, so they are now accessible alongside your Table Mountain Wikipedia search."
        self.assertEqual(checkpoint.clean(request, said), checkpoint.APART)
        honest = "They are not next to that page."
        self.assertEqual(checkpoint.clean(request, honest), honest)


if __name__ == "__main__":
    unittest.main()
