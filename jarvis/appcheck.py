"""How many of your installed apps does Jarvis find by their own name? Opens nothing.  .\\run.ps1 -Mode apps"""
from . import names
from .tools import apps


def main() -> int:
    listed = names.installed()
    if not listed:
        print("I could not read the Start Menu list (this needs Windows).")
        return 2
    good, total, missed = apps.resolves(listed)
    with_id = sum(1 for n in listed if names.app_id(n))
    print(f"{good} of {total} installed apps resolve to the right app by name; {with_id} of {total} have an AppID to launch.")
    for name in missed:
        print(f"  not found by its own name: {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
