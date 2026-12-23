"""Project check: read-only GitHub status of the repositories you list (PROJECT_REPOS=owner/name,owner/name in .env)."""
import json
import os
import re
import urllib.error
import urllib.request

from . import result as res

API = "https://api.github.com"


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def repos():
    return [r.strip() for r in os.getenv("PROJECT_REPOS", "").split(",") if re.fullmatch(r"\s*[\w.-]+/[\w.-]+\s*", r)]


def get(path):
    """GET only. GITHUB_TOKEN (read-only) is needed for private repositories; it is never printed."""
    headers = {"User-Agent": "jarvis", "Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=10) as reply:
        return json.load(reply)


def status(repo, fetch=get) -> str:
    name = repo.split("/")[1]
    try:
        pulls = fetch(f"/repos/{repo}/pulls?state=open&per_page=30")
        runs = fetch(f"/repos/{repo}/actions/runs?per_page=1").get("workflow_runs", [])
    except (urllib.error.URLError, OSError, ValueError) as err:
        code = getattr(err, "code", None)
        return f"{name}: I could not read it" + (" (private or not found; it needs GITHUB_TOKEN)." if code == 404 else ".")
    build = (runs[0].get("conclusion") or runs[0].get("status")) if runs else "no builds"
    return f"{name}: {len(pulls)} open pull request{'' if len(pulls) == 1 else 's'}, last build {build}."


def check(fetch=get):
    if not repos():
        return _say(res.failed, "No repositories are set. Put PROJECT_REPOS=owner/name in your .env file.", "nothing set", "the setting")
    return _say(res.ok, " ".join(status(r, fetch) for r in repos()), "read from GitHub")


def job(t: str, original: str = ""):
    if re.fullmatch(r"(?:check (?:on )?(?:my )?projects?|project (?:check|status)|how are my (?:projects|repos))", t):
        return lambda: check()
    return None


def try_local(t: str, original: str = ""):
    """Do it, or None when the words are not for this feature."""
    todo = job(t, original)
    return todo() if todo else None
