"""`.\\run.ps1 -Mode chess-setup`: download the official Stockfish into engines\\ (not in git). Shows the size and asks first."""
import hashlib
import io
import json
import shutil
import sys
import urllib.request
import zipfile

from . import config, confirm

LATEST = "https://api.github.com/repos/official-stockfish/Stockfish/releases/latest"
FROM = "https://github.com/official-stockfish/Stockfish/releases/download/"  # the only place a download may come from
KEEP_FREE = 8 * 1024 ** 3


def pick(assets):
    """The Windows build for this PC: the "universal" one (Stockfish 19 on, it picks AVX2 itself), else AVX2, else plain 64-bit."""
    windows = [a for a in assets if "windows" in a["name"].lower() and a["name"].lower().endswith(".zip")]
    for wanted in ("x86-64-universal", "x86-64-avx2", "x86-64"):
        for asset in windows:
            if asset["name"].lower().removesuffix(".zip").endswith(wanted) and asset["browser_download_url"].startswith(FROM):
                return asset
    return None


def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jarvis-setup"}), timeout=60).read()


def main(ask=input, get=_get, free=None) -> int:
    assets = json.loads(get(LATEST))["assets"]
    asset = pick(assets)
    if asset is None:
        print("I could not find a Windows build in the latest official release, so nothing was downloaded.")
        print("It has: " + ", ".join(a["name"] for a in assets))
        return 1
    size = asset["size"]
    free = shutil.disk_usage(config.ROOT).free if free is None else free
    if free - 3 * size < KEEP_FREE:
        print(f"Not enough room: {free / 1024 ** 3:.1f} GB free and I keep 8 GB free. Nothing was downloaded.")
        return 1
    if not confirm.is_yes(ask(f"Download {asset['name']} ({size / 1024 ** 2:.0f} MB) from the official Stockfish release? (yes/no) ")):
        print("Nothing was downloaded.")
        return 1
    data = get(asset["browser_download_url"])
    want = (asset.get("digest") or "").removeprefix("sha256:")
    if want and hashlib.sha256(data).hexdigest() != want:
        print("The download does not match the release's checksum, so I threw it away.")
        return 1
    folder = config.ROOT / "engines"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(folder)  # zipfile strips drive letters and ".." from names
    print(f"Stockfish is in {folder}. Jarvis uses it by himself whenever a board is in front.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
