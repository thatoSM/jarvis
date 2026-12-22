from ddgs import DDGS

from .. import offline
from .. import result as res


def web_search(query: str) -> str:
    """Search the web and return the top results (title, snippet, link).

    Args:
        query: What to search for.
    """
    try:
        results = DDGS().text(query, max_results=5)
    except Exception as err:  # network/rate-limit errors shouldn't crash the chat
        if offline.is_offline():
            return res.failed("I'm offline, so I can't search the web. " + offline.CAPABILITIES, "offline")
        return res.failed(f"Search failed: {err}", "search_failed", say="The web search failed.")
    if not results:
        return res.ok("No results found.", "the search service")
    return res.ok("\n".join(f"- {r['title']}: {r['body']} ({r['href']})" for r in results), "the search service")
