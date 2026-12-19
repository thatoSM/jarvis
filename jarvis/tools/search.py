from ddgs import DDGS

from .. import offline


def web_search(query: str) -> str:
    """Search the web and return the top results (title, snippet, link).

    Args:
        query: What to search for.
    """
    try:
        results = DDGS().text(query, max_results=5)
    except Exception as err:  # network/rate-limit errors shouldn't crash the chat
        if offline.is_offline():
            return "I'm offline, so I can't search the web. " + offline.CAPABILITIES
        return f"Search failed: {err}"
    if not results:
        return "No results found."
    return "\n".join(f"- {r['title']}: {r['body']} ({r['href']})" for r in results)
