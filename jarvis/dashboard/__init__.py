"""The system dashboard: discover what is on this PC, check its health, say a short summary, answer questions.
  python -m jarvis.dashboard            print the full report
  python -m jarvis.dashboard --json     the raw snapshot
  python -m jarvis.dashboard --speak    print only the spoken summary"""
from .checks import details, health, spoken_summary  # noqa: F401
from .scanner import CACHE, Cache, scan  # noqa: F401
