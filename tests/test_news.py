"""News watches: what counts as new and important, the commands, and the two sources' answers (made-up, no internet)."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis import config, features, news, pagetext
from jarvis.tools import timers

RSS = b"""<rss><channel><item><title>Eskom announces stage 4 load shedding - News24</title><link>https://news.google.com/a</link>
<pubDate>Sat, 26 Dec 2026 08:00:00 GMT</pubDate><source url="https://www.news24.com">News24</source></item></channel></rss>"""
GDELT = json.dumps({"articles": [{"title": "Stage 4 load shedding announced by Eskom", "url": "https://www.iol.co.za/x",
                                  "domain": "iol.co.za", "seendate": "20261226T090000Z"}]}).encode()


def article(title, site, when=None):
    return {"title": title, "url": f"https://{site}/{len(title)}", "source": site, "site": site, "when": when or time.time()}


class News(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.said = []
        for patch in (mock.patch.object(config, "DATA_DIR", Path(folder.name)), mock.patch.object(timers, "_notify", self.said.append),
                      mock.patch("jarvis.offline.is_offline", lambda *a: False), mock.patch.object(config, "FORCE_OFFLINE", False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(pagetext.forget)

    def look(self, articles, now=None):
        with mock.patch.object(news, "fetch", lambda topic: articles):
            return news.check(now)

    def test_first_look_is_silent_but_listed(self):
        news.add("load shedding")
        self.assertEqual(self.look([article("Load shedding returns tonight", "a.com"), article("Load shedding returns tonight", "b.com")]), [])
        self.assertEqual(news.latest()[0]["sites"], 2)

    def test_one_line_only_when_new_and_on_two_sites(self):
        news.add("load shedding")
        self.look([])
        first = article("Eskom announces stage 4 load shedding", "a.com")
        self.assertEqual(self.look([first]), [])  # one site only
        second = article("Stage 4 load shedding announced by Eskom", "b.com")
        lines = self.look([first, second])
        self.assertEqual(len(lines), 1)
        self.assertIn("News on load shedding:", lines[0])
        self.assertEqual(self.said, lines)
        self.assertEqual(self.look([first, second]), [])  # said once
        self.assertTrue(pagetext.recent())  # a headline is outside text

    def test_off_topic_and_old_stories_are_left_out(self):
        news.add("load shedding")
        self.look([article("Rugby final tonight", "a.com"), article("Load shedding ends", "b.com", time.time() - 5 * 86400)])
        self.assertEqual(news.latest(), [])

    def test_at_most_one_line_an_hour(self):
        news.add("eskom")
        self.look([])
        now = time.time()
        self.assertTrue(self.look([article("Eskom tariff rises sharply", s) for s in ("a.com", "b.com")], now))
        later = [article("Eskom chief executive resigns", s) for s in ("a.com", "b.com")]
        self.assertEqual(self.look(later, now + 60), [])
        self.assertTrue(self.look(later, now + news.GAP_SECONDS + 60))

    def test_no_answer_and_offline_say_nothing(self):
        news.add("eskom")
        self.assertEqual(self.look(None), [])
        self.assertFalse(news.load()[0]["ready"])  # the first real look is still to come
        with mock.patch.object(config, "FORCE_OFFLINE", True):
            self.assertEqual(self.look([article("Eskom news", "a.com")]), [])
        self.assertEqual(self.said, [])

    def test_stopped_while_loading_stays_stopped(self):
        news.add("eskom")
        with mock.patch.object(news, "fetch", lambda topic: news.stop_watch() and []):
            news.check()
        self.assertEqual(news.load(), [])

    def test_voice_commands(self):
        self.assertIn("Watching for news about load shedding", str(features.try_local("watch for news about load shedding")))
        self.assertIn("load shedding", str(features.try_local("what news are you watching")))
        self.assertIn("stopped", str(features.try_local("stop watching news about load shedding")))
        self.assertIsNone(features.try_local("watch a video about cats"))
        self.assertIn("password", str(news.add("my password")).lower())

    def test_both_sources_are_read_and_joined(self):
        with mock.patch.object(news, "_get", lambda url: RSS if "google" in url else GDELT), mock.patch.object(news, "GDELT_GAP", 0):
            found = news.fetch("load shedding")
        self.assertEqual([a["site"] for a in found], ["news24.com", "iol.co.za"])
        self.assertEqual(found[0]["title"], "Eskom announces stage 4 load shedding")
        watch = {"topic": "load shedding", "stories": []}
        news.merge(watch, found, found[1]["when"])
        self.assertEqual(len(watch["stories"]), 1)


if __name__ == "__main__":
    unittest.main()
