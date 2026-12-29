"""pc_open_link: the page's real links, chosen by name or place, and checked afterwards. No Windows: the links are given."""
import unittest
from unittest import mock

from jarvis import claims, config, sight, uia, winfocus
from jarvis import result as res
from jarvis.tools import apps, links, pc

PAGE = "Videos - YouTube - Microsoft\u200b Edge"
LINKS = [{"i": 0, "name": "Home", "url": "https://www.youtube.com/"},
         {"i": 1, "name": "12:01", "url": "https://www.youtube.com/watch?v=aaa&pp=x"},
         {"i": 2, "name": "SIDE AWARDS 12 minutes", "url": "https://www.youtube.com/watch?v=aaa"},
         {"i": 3, "name": "Older film", "url": "https://www.youtube.com/watch?v=bbb"},
         {"i": 4, "name": "Delete account", "url": "https://example.com/delete"}]


class OpenLink(unittest.TestCase):
    def setUp(self):
        self.title, self.followed, self.started = PAGE, [], []
        self.works = True
        for target, name, value in ((sight, "foreground_title", lambda: self.title), (winfocus, "front", lambda: 1),
                                    (uia, "links", lambda h: {"url": "https://www.youtube.com/@x/videos", "links": LINKS}),
                                    (uia, "follow", self.follow), (apps, "_start_browser", self.start), (links, "SETTLE", 0.0)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def follow(self, handle, index):
        self.followed.append(index)
        if self.works:
            self.title = "SIDE AWARDS - YouTube - Microsoft\u200b Edge"
        return True

    def start(self, url):
        self.started.append(url)
        return True

    def test_the_first_video_is_opened_and_proven_by_the_page_in_front(self):
        done = res.of(links.pc_open_link(number=1, address_has="watch"))
        self.assertEqual((done.status, done.checked), (res.OK, "the page in front is the chosen one"))
        self.assertEqual(self.followed, [2])  # the picture and the title go to one place: one entry
        self.assertEqual(self.started, [])

    def test_nothing_opened_means_the_address_is_tried_and_then_it_is_said(self):
        self.works = False
        done = res.of(links.pc_open_link(name="older film"))
        self.assertEqual(done.status, res.UNCONFIRMED)
        self.assertEqual(self.started, ["https://www.youtube.com/watch?v=bbb"])
        self.assertIn("Do not say it is open", str(done))

    def test_the_right_address_is_enough_whatever_the_title_says_and_no_second_tab(self):
        def bare(handle, index):
            self.title = "YouTube - Microsoft\u200b Edge"
            return True
        with mock.patch.object(uia, "follow", bare), \
                mock.patch.object(uia, "links", lambda h: {"url": "https://www.youtube.com/watch?v=aaa" if "YouTube -" in self.title else "", "links": LINKS}):
            done = res.of(links.pc_open_link(number=1, address_has="watch"))
        self.assertEqual((done.status, self.started), (res.OK, []))
        self.assertIn("still be loading", str(done))

    def test_a_reload_that_lands_elsewhere_is_not_proven_by_an_earlier_page(self):
        # the click reaches nothing, and the fresh load opens a tab that is some other page
        def elsewhere(url):
            self.title = "Sign in - Microsoft\u200b Edge"
            return True
        self.works = False
        with mock.patch.object(apps, "_start_browser", elsewhere):
            done = res.of(links.pc_open_link(name="older film"))
        self.assertEqual(done.status, res.UNCONFIRMED)

    def test_the_old_title_is_no_proof(self):
        self.title, self.works = "SIDE AWARDS - YouTube - Microsoft\u200b Edge", False
        with mock.patch.object(uia, "links", lambda h: {"url": "https://www.youtube.com/@x/videos", "links": LINKS}):
            self.assertEqual(res.of(links.pc_open_link(name="side awards")).status, res.UNCONFIRMED)

    def test_a_list_is_only_a_look(self):
        done = res.of(links.pc_open_link())
        self.assertIn("1. SIDE AWARDS", str(done))
        self.assertNotIn("Home", str(done))  # this site's own front page is no choice on it
        self.assertEqual(done.checked, "read the links")

    def test_a_risky_link_and_no_web_page_are_refused(self):
        self.assertEqual(res.of(links.pc_open_link(name="delete account")).status, res.REFUSED)
        self.title = "Untitled - Notepad"
        self.assertEqual(res.of(links.pc_open_link(number=1)).status, res.FAILED)

    def test_he_is_given_the_tool_and_told_when_to_use_it(self):
        self.assertIn(links.pc_open_link, pc.PC_TOOLS)
        self.assertIn("pc_open_link", config.PC_PROMPT)

    def test_a_step_cannot_click_numbers(self):
        with self.assertRaises(ValueError):
            pc._parse_step("click 213, 396")

    def test_a_number_from_a_list_nobody_saw_reads_the_list_first(self):
        links._read[0] = None
        first = res.of(links.pc_open_link(number=1))
        self.assertEqual((first.checked, self.followed), ("read the links", []))
        self.assertEqual(first.status, res.PARTIAL)  # asked for one and got the list: that is not "ok"
        self.assertIn("NOT OPENED YET", str(first))
        self.assertEqual(res.of(links.pc_open_link(number=1)).checked, "the page in front is the chosen one")

    def test_a_video_picked_needs_the_address_checked_open_and_playing_needs_sound(self):
        words = "I have navigated to the channel and selected their most recent video."
        opened = mock.Mock(results=[("pc_open_link", res.ok("x", "the page in front is the chosen one"))], words="select it")
        clicked = mock.Mock(results=[("pc_click", res.ok("x", "clicked"))], words="select it")
        claims.done.clear()
        self.assertEqual(claims.unproven(opened, words), "")
        claims.done.clear()
        self.assertEqual(claims.unproven(clicked, words), "act")

    def test_reading_the_list_is_no_proof_of_having_opened_anything(self):
        req = mock.Mock(results=[("pc_open_link", res.of(links.pc_open_link()))], words="open it")
        self.assertEqual(claims.unproven(req, "I have opened it."), "act")

    def test_their_most_recent_video_ends_on_the_right_page_after_the_list(self):
        import replay
        said = "No, I wanted you to open their main channel and select their most recent video."
        links._read[0] = None
        c = replay.Replay(self)
        c.fake("open_website", "Opened the channel's list of videos.")
        c.tool(links.pc_open_link)
        c.hears(said)
        c.calls("open_website", url="https://www.youtube.com/@x/videos")
        self.assertIn("NOT OPENED YET", c.calls("pc_open_link", number=1))
        line = c.c.session
        self.assertFalse(c.says("I've selected their most recent video."))  # nothing is open: not heard
        c.c.session = line  # saying the PC's own sentence swaps the fake line for one that only sends
        self.assertEqual(self.followed, [])
        self.assertIn("Opened the link 'SIDE AWARDS", c.calls("pc_open_link", number=1))  # the same call again goes through
        self.assertEqual((self.followed, self.title), ([2], "SIDE AWARDS - YouTube - Microsoft\u200b Edge"))


class ShownWhereYouCanSee(unittest.TestCase):
    def test_a_video_asked_for_opens_in_your_own_browser(self):
        from jarvis import confirm
        from jarvis.browser import agent, engine, tools
        confirm.begin_turn("Put on their newest video on YouTube.")
        with mock.patch.object(apps, "open_website", return_value="opened in yours") as yours, \
                mock.patch.object(engine, "is_hidden", lambda: False):
            self.assertIn("opened in yours", str(tools.web_open("https://www.youtube.com/@x/videos")))
            self.assertIn("open_website", str(agent.web_task("Put on their newest video on YouTube")))
        yours.assert_called_once()

    def test_the_newest_video_means_the_channels_list_by_date(self):
        words = "Go to the channel and put on their newest video."
        self.assertEqual(apps._dated_list("https://www.youtube.com/@x", words), "https://www.youtube.com/@x/videos")
        self.assertEqual(apps._dated_list("https://www.youtube.com/@x", "Open their channel."), "https://www.youtube.com/@x")
        self.assertEqual(apps._dated_list("https://example.org/@x", words), "https://example.org/@x")


if __name__ == "__main__":
    unittest.main()
