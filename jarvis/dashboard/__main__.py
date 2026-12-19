import json
import sys

from .. import config
from . import checks, scanner as scanmod


def main(argv):
    snap = scanmod.scan(ollama_url=config.OLLAMA_URL, ollama_model=config.OLLAMA_MODEL)
    scanmod.save(snap)
    if "--json" in argv:
        print(json.dumps(snap, indent=1))
        return 0
    print(checks.spoken_summary(snap))
    if "--speak" in argv:
        return 0
    print()
    for topic in ("health", "disks", "memory", "gpu", "temperatures", "network", "tools", "startup", "apps", "services", "repos"):
        print(f"== {topic} ==\n{checks.details(snap, topic, limit=40)}\n")
    print(f"Scanned in {snap['seconds']} s. Saved to data/dashboard.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
