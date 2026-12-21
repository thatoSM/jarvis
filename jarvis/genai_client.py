"""One place that builds the Gemini client for Live (Gemini Live needs the v1beta API; the SDK default is not enough)."""
from . import config

LIVE_API_VERSION = "v1beta"  # fixed in code on purpose: it used to depend on GOOGLE_GENAI_API_VERSION in .env, and a missing line broke Live


def live_client(genai, types):
    """A genai.Client pinned to v1beta. genai/types are passed in so tests can fake the SDK."""
    return genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(api_version=LIVE_API_VERSION))
