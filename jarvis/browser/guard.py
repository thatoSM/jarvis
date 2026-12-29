"""The safety rule of the browser, in code: no submitting, buying, sending or deleting without your spoken yes, never a password
or a payment, and in a hidden window nothing risky at all. Scripts replayed from memory go through here too."""
import re
from urllib.parse import urlparse

from .. import myrules, routines
from .. import result as res

# buttons that change something for real, on top of your ASK FIRST list (data\my-rules.txt)
_RISKY = re.compile(r"\b(submit|send|buy|pay|order|check ?out|delete|remove|erase|post|publish|confirm|book|reserve|donate|bid|"
                    r"subscribe|unsubscribe|deactivate|close account|sign up|register|apply|transfer|withdraw|save changes|empty)\b", re.I)
_SECRET_NAME = re.compile(r"card ?number|security code|\bcvc\b|expiry", re.I)


def site(url: str) -> str:
    return urlparse(url or "").netloc.removeprefix("www.") or "this page"


def _secret(element) -> bool:
    name = element.get("name", "")
    return bool(element.get("secret") or routines.SECRET.search(name) or _SECRET_NAME.search(name))


def window_refusal(title: str, url: str = ""):
    """Pages nothing is ever clicked or typed on."""
    if why := myrules.never_input(title):
        return res.refused(why, "blocked_app", why)
    return None


def click(element, title: str, url: str):
    """(refusal, None), (None, question to ask) or (None, None) = just do it."""
    if refusal := window_refusal(title, url):
        return refusal, None
    name = element.get("name", "")
    if myrules.payment(name, title):
        words = f"'{name}' makes a payment, and I never do payments. Please press it yourself."
        return res.refused(words, "money_page", words), None
    category = myrules.asks_for(name)
    risky = category or _RISKY.search(name) or (element.get("submits") and not element.get("search"))
    if not risky:
        return None, None
    verb = category.capitalize() + ": press" if category in ("delete", "send", "post", "buy", "install") else "Press"
    return None, f"{verb} '{name or 'the unnamed button'}' on {site(url)}?"


def typing(element, title: str, url: str):
    if refusal := window_refusal(title, url):
        return refusal
    if _secret(element):
        words = "That is a password or card box. I never type those: please type it yourself, then tell me to carry on."
        return res.refused(words, "password", words)
    return None


def enter(element, title: str, url: str):
    """The question to ask before Enter is pressed in this element, or None. Only a search box is free."""
    if element is None:
        return None
    if element.get("role") == "link":
        return click(element, title, url)[1]
    if not element.get("text"):
        return click(element, title, url)[1]
    if myrules.enter_category(title, element.get("name", "")):
        return f"Send: press Enter in '{element.get('name')}' on {site(url)}?"
    if element.get("search"):
        return None
    return f"Submit: press Enter in '{element.get('name')}' on {site(url)}?"


_SHOW_ME = re.compile(r"\b(play|put on|watch)\b", re.I)
_SOMETHING_SHOWN = re.compile(r"\b(video|song|music|episode|trailer|youtube|film|movie)\b", re.I)


def for_your_eyes(words: str) -> bool:
    """You asked to have something played or shown: that happens in your own browser, where you can see and hear it."""
    return bool(_SHOW_ME.search(words or "") and _SOMETHING_SHOWN.search(words or ""))


def web_address(url: str):
    """(clean address, None) or (None, refusal). Only real web pages: no files, no browser settings."""
    url = (url or "").strip()
    if url and "://" not in url and re.match(r"^[\w.-]+\.[a-z]{2,}(?::\d+)?(?:[/?#].*)?$", url, re.I):
        url = "https://" + url
    if not re.match(r"^https?://[^\s]+$", url, re.I):
        return None, res.refused("I only open web addresses that start with http or https.", "bad_name", "That is not a web address.")
    return url, None


# a job that only reads: the only kind that is rehearsed, or retried overnight
_CHANGES = re.compile(r"\b(send|submit|post|reply|buy|order|pay|purchase|delete|remove|log ?in|sign ?in|sign ?up|register|book|reserve|"
                      r"check ?out|subscribe|unsubscribe|messages?|e-?mail|comment|upload|download|install|add to (?:my )?(?:cart|basket)|"
                      r"my (?:account|inbox|orders|profile)|fill (?:in|out)|save|change|update|apply|vote|like|follow)\b", re.I)


def read_only_task(task: str) -> bool:
    return bool((task or "").strip()) and not _CHANGES.search(task)
