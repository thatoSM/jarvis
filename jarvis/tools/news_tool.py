"""Tools for the model: news watches (jarvis/news.py), for the ways of asking that the fast commands do not cover."""
from .. import features, news
from .. import result as res


def watch_news(topic: str) -> str:
    """Keep checking the news about a topic in the background and speak only when something new and important appears.
    Use for 'watch for news about X' or 'let me know if anything happens with X'. For one look at the news now use web_search.

    Args:
        topic: A few words, like 'load shedding'.
    """
    if not features.on("news"):
        return res.refused("News watches are switched off. Say 'turn on news watches' first.", "off")
    return news.add(topic)


def stop_news_watch(topic: str = "") -> str:
    """Stop watching the news about a topic.

    Args:
        topic: Words from the topic. Empty stops every watch.
    """
    return news.stop_watch(topic)


def watched_news() -> str:
    """The topics being watched and the newest stories found, each with its source and link."""
    if not news.latest(1):
        return news.listing()
    return news.report()


NEWS_TOOLS = [watch_news, stop_news_watch, watched_news]
