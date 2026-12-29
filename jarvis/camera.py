"""The camera, off unless you turn it on. It is its own program (python -m jarvis.camera), so it never slows the voice.

Hand gestures, read on this PC by MediaPipe (free, processor only):
    open hand = stop talking    fist = mute / unmute    victory sign = next track    point up / thumb down = scroll up / down
It writes one small picture for the app's camera panel (data/camera.jpg, overwritten, removed when the camera goes off).
While Jarvis is watching live (jarvis/camsight.py) no file is written: pictures stay in shared memory, and hand signs are off.
Nothing is recorded or sent anywhere. Only "look at this" questions send one picture to Gemini (jarvis/tools/camera_tool.py)."""
import importlib.util
import json
import os
import struct
import subprocess
import sys
import threading
import time

from . import config
from . import result as res
from .winproc import NO_WINDOW

HOLD, COOLDOWN, SCROLL_EVERY = 0.6, 1.5, 0.5
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/latest/gesture_recognizer.task"
GESTURES = {"Open_Palm": "stop", "Closed_Fist": "mute", "Victory": "next", "Pointing_Up": "up", "Thumb_Down": "down"}
MISSING = "The camera parts are not installed (about 200 MB). Say \"turn on the camera\" and I will offer the download."
# Windows notes here which app has the webcam now (a stop time of 0 means "still using it")
USE_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
_said = {}  # how often each problem has been said, so the same line is never repeated
_installing = ""


def _flag():
    return config.DATA_DIR / "camera.on"


def status_file():
    return config.DATA_DIR / "camera.json"


def picture_file():
    return config.DATA_DIR / "camera.jpg"


def model_file():
    return config.DATA_DIR / "models" / "gesture_recognizer.task"


# ---------- live watching: pictures stay in memory ----------
FRAME_NAME, FRAME_BYTES, FRAME_SIDE = "JarvisCameraFrame", 1 << 20, 768  # 768x768 is what Gemini Live recommends
_HEAD = struct.Struct("<IdI")  # counter (odd while being written), time, length


def live_file():
    return config.DATA_DIR / "camera.live"


def set_live(paused: str = "") -> None:
    """The voice program says it is watching. It repeats this all the time, so a program that died stops counting."""
    live_file().parent.mkdir(parents=True, exist_ok=True)
    _write(live_file(), json.dumps({"at": time.time(), "paused": paused}).encode())


def clear_live() -> None:
    live_file().unlink(missing_ok=True)


def live_state(now=None):
    """{"paused": why or ""} while Jarvis is watching, else None."""
    try:
        found = json.loads(live_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    now = time.time() if now is None else now
    return {"paused": found.get("paused", "")} if now - found.get("at", 0) < 3 else None


class FrameOut:
    """The newest picture, in shared memory: the other programs of Jarvis read it, nothing reaches the disk."""

    def __init__(self):
        from multiprocessing import shared_memory
        try:
            self.shm = shared_memory.SharedMemory(name=FRAME_NAME, create=True, size=FRAME_BYTES)
        except FileExistsError:  # a reader still holds the block of an earlier camera program
            self.shm = shared_memory.SharedMemory(name=FRAME_NAME)
        self.count = 0

    def write(self, jpeg: bytes) -> None:
        if len(jpeg) > FRAME_BYTES - _HEAD.size:
            return
        buf = self.shm.buf
        _HEAD.pack_into(buf, 0, self.count + 1, 0.0, 0)
        buf[_HEAD.size:_HEAD.size + len(jpeg)] = jpeg
        self.count += 2
        _HEAD.pack_into(buf, 0, self.count, time.time(), len(jpeg))

    def clear(self) -> None:
        self.write(b"")

    def close(self) -> None:
        self.clear()
        self.shm.close()
        try:
            self.shm.unlink()
        except FileNotFoundError:
            pass


def read_frame(max_age: float = 1.0) -> bytes:
    """The newest live picture (JPEG), or b"" when there is none or it is old."""
    from multiprocessing import shared_memory
    try:
        shm = shared_memory.SharedMemory(name=FRAME_NAME)
    except (OSError, ValueError):
        return b""
    try:
        count, at, length = _HEAD.unpack_from(shm.buf, 0)
        data = bytes(shm.buf[_HEAD.size:_HEAD.size + length])
        whole = count % 2 == 0 and _HEAD.unpack_from(shm.buf, 0)[0] == count
        return data if whole and time.time() - at <= max_age else b""
    finally:
        shm.close()


def picture(max_age: float = 0.0) -> bytes:
    """One picture for a question or the app's panel, wherever it is kept now. max_age: b"" when it is older than that."""
    if live_state() is not None:
        return read_frame()
    try:
        if max_age and time.time() - picture_file().stat().st_mtime > max_age:
            return b""
        return picture_file().read_bytes()
    except OSError:
        return b""


def square_jpeg(frame) -> bytes:
    """A camera frame (BGR) as a 768x768 JPEG. Black bars, not a crop: something held up at the edge must stay in."""
    import io
    from PIL import Image, ImageOps
    image = ImageOps.pad(Image.fromarray(frame[:, :, ::-1].copy()), (FRAME_SIDE, FRAME_SIDE), color="black")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=70)
    return out.getvalue()


def installed() -> bool:
    return model_file().exists() and all(importlib.util.find_spec(m) is not None for m in ("mediapipe", "cv2"))


def missing() -> str:
    return "" if installed() else MISSING


def app_name(entry: str) -> str:
    """'Microsoft.WindowsCamera_8wekyb3d8bbwe' or 'C:#Program Files#Zoom#Zoom.exe' -> what you call it."""
    if entry.startswith("Microsoft.WindowsCamera"):
        return "the Camera app"
    if "#" in entry:
        return entry.split("#")[-1].rsplit(".", 1)[0]
    return entry.split("_")[0].split(".")[-1]


def holder() -> str:
    """The name of another app that has the webcam right now, or "". Windows gives it to one at a time."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return ""
    import ctypes
    import winreg
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_ulonglong
    boot = time.time() - ticks() / 1000  # an app that crashed before the last restart still looks "in use"
    for path in (USE_KEY, USE_KEY + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as apps:
                for i in range(winreg.QueryInfoKey(apps)[0]):
                    entry = winreg.EnumKey(apps, i)
                    name = app_name(entry)
                    if name.lower().startswith(("python", "jarvis", "nonpackaged")):
                        continue  # that is our own camera program
                    try:
                        with winreg.OpenKey(apps, entry) as one:
                            began = winreg.QueryValueEx(one, "LastUsedTimeStart")[0] / 1e7 - 11644473600
                            ended = winreg.QueryValueEx(one, "LastUsedTimeStop")[0]
                    except OSError:
                        continue
                    if ended == 0 and began >= boot:
                        return name
        except OSError:
            continue
    return ""


def _times(problem: str) -> int:
    _said[problem] = _said.get(problem, -1) + 1
    return _said[problem]


def busy(app: str):
    """Another app holds the webcam. A different answer each time; None once it has been closed for you."""
    n = _times("busy")
    if n == 0:
        line = f"Close {app}, it is holding the webcam."
    elif app == "the Camera app" and n == 1:
        from . import confirm
        if (no := confirm.permission("The Camera app still has the webcam. Close it for you?")) is not None:
            return no
        subprocess.run(["taskkill", "/IM", "WindowsCamera.exe", "/F"], capture_output=True, creationflags=NO_WINDOW)
        time.sleep(1.0)
        if not holder():
            return None
        line = "I could not close it. Please use the X at the top right of the Camera app."
    else:
        lines = (f"{app[:1].upper()}{app[1:]} has not let go. Quit it fully, check the icons by the clock, then ask again.",
                 f"Still blocked by {app}. Restarting the PC will free the camera if closing it does not.")
        line = lines[n % 2]
    return res.failed(line, "camera_busy", say=line)


def _offer():
    """The parts are missing: say so and ask once, by voice, whether to download them."""
    global _installing
    from . import confirm
    n = _times("missing")
    if _installing:
        line = ("The camera parts are still downloading. I'll tell you when the camera is on.",
                "Not finished yet. It is about 200 MB, so give it a few minutes.")[n % 2]
        return res.ok(line, "the download is running", say=line)
    question = ("The camera parts are not installed. Download them now, about 200 MB?",
                "I still cannot see without those 200 MB of camera parts. Start the download?",
                "Say yes and I fetch the camera parts myself. Shall I?")[n % 3]
    if (no := confirm.permission(question)) is not None:
        if no.reason != "user_no":
            return no
        line = ("Okay, no download. The camera stays off.", "Fine, leaving the camera off.")[n % 2]
        return res.refused(line, "user_no", say=line)
    _installing = "Starting the download..."
    threading.Thread(target=_finish_install, daemon=True, name="camera-install").start()
    line = "Downloading them now. I'll tell you when the camera is on."
    return res.ok(line, "the download started", say=line)


def _finish_install():
    global _installing
    from .tools import timers  # the same voice that says a timer is done
    try:
        problem = install(lambda step: print(f"({step})"))
    finally:
        _installing = ""
    timers._notify(problem or turn_on().say)


def turn_on():
    """"Turn on the camera": says "on" only when it really is, else what is in the way."""
    from . import features
    if not installed():
        features.set_on("camera", False)
        return _offer()
    if (app := holder()) and (problem := busy(app)) is not None:
        features.set_on("camera", False)
        return problem
    features.set_on("camera", True)
    if not start():
        features.set_on("camera", False)
        return res.failed("I could not start the camera.", "not_started", say="I could not start the camera.")
    end = time.monotonic() + 8
    while time.monotonic() < end:
        now = status()
        if now["error"]:
            features.set_on("camera", False)
            shutdown()
            line = now["error"][:1].upper() + now["error"][1:].rstrip(".") + "."
            return res.failed(line, "camera_error", say=line)
        if picture():
            _said.clear()
            return res.ok("The camera is on.", "a picture arrived", say="The camera is on.")
        time.sleep(0.2)
    line = "The camera is still starting. Give it a few seconds."
    return res.ok(line, "the camera program was started", say=line)


def status(now=None) -> dict:
    """{"on": the program is running, "gesture": the last one, "error": why not}. It writes at least once a second."""
    now = time.time() if now is None else now
    try:
        found = json.loads(status_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    alive = now - found.get("at", 0) < 4
    return {"on": alive and _flag().exists() and not found.get("error"), "gesture": found.get("gesture", "") if alive else "",
            "error": found.get("error", "") if _flag().exists() else ""}


def start() -> bool:
    """Start the camera program unless it is already running. False when it cannot."""
    if not installed() or config.UNDER_TEST:
        return False
    _flag().parent.mkdir(parents=True, exist_ok=True)
    _flag().write_text("on", encoding="utf-8")
    if not status()["on"]:
        _status(starting=True)  # so a second caller does not start a second one
        try:
            subprocess.Popen([sys.executable, "-m", "jarvis.camera"], cwd=str(config.ROOT), creationflags=NO_WINDOW)
        except OSError:
            return False
    return True


def shutdown() -> None:
    _flag().unlink(missing_ok=True)
    clear_live()
    picture_file().unlink(missing_ok=True)


def off_at_start() -> None:
    """The camera never comes back by itself after a restart: you turn it on."""
    from . import features
    if features.on("camera"):
        features.set_on("camera", False)
    shutdown()


def install(say=print) -> str:
    """Download the camera parts (about 200 MB, once). Returns "" or what went wrong."""
    try:
        say("Downloading the camera parts...")
        done = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(config.ROOT / "requirements-camera.txt")],
                              capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
        if done.returncode:
            return f"The download failed: {(done.stderr or done.stdout).strip()[-200:]}"
        if not model_file().exists():
            say("Downloading the hand model...")
            import urllib.request
            model_file().parent.mkdir(parents=True, exist_ok=True)
            tmp = model_file().with_suffix(".tmp")
            urllib.request.urlretrieve(MODEL_URL, tmp)
            os.replace(tmp, model_file())
        importlib.invalidate_caches()
    except Exception as err:
        return f"The download failed: {err}"
    return "" if installed() else "The download finished, but the camera parts still do not load."


class Gestures:
    """A gesture counts after it is held, once; scrolling repeats while you keep holding."""

    def __init__(self):
        self.name, self.since, self.done = "", 0.0, -COOLDOWN

    def seen(self, label, now) -> str:
        action = GESTURES.get(label, "")
        if action != self.name:
            self.name, self.since, self.fired = action, now, False
        if not action or now - self.since < HOLD:
            return ""
        if action in ("up", "down"):
            if now - self.done < SCROLL_EVERY:
                return ""
        elif self.fired or now - self.done < COOLDOWN:
            return ""
        self.done, self.fired = now, True
        return action


def act(action: str) -> None:
    if action == "stop":
        from . import hud
        hud.stop_file().write_text(str(time.time()), encoding="utf-8")
        return
    if sys.platform != "win32":
        return
    import ctypes
    user32 = ctypes.windll.user32
    if action in ("up", "down"):
        user32.mouse_event(0x0800, 0, 0, 360 if action == "up" else -360, 0)  # mouse wheel
        return
    key = {"mute": 0xAD, "next": 0xB0}[action]  # the keyboard's own mute and next-track keys
    user32.keybd_event(key, 0, 0, 0)
    user32.keybd_event(key, 0, 2, 0)


def _write(path, data: bytes):
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass  # the app is reading it this instant: the next one will do


def _status(**values):
    status_file().parent.mkdir(parents=True, exist_ok=True)
    _write(status_file(), json.dumps({"at": time.time(), **values}).encode())


def main() -> int:
    if sys.platform == "win32":
        import ctypes
        _one = ctypes.windll.kernel32.CreateMutexW(None, False, "JarvisCamera")  # noqa: F841  (held while we live)
        if ctypes.windll.kernel32.GetLastError() == 183:
            return 0
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal
    camera = frames = None
    try:
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision
        finder = vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
            base_options=BaseOptions(model_asset_buffer=model_file().read_bytes()), running_mode=vision.RunningMode.VIDEO))
        camera = cv2.VideoCapture(int(os.getenv("CAMERA_INDEX", "0")), cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        if not camera.isOpened():
            raise RuntimeError("I found no webcam I could open. Is it plugged in, and not used by another app")
        looked = 0.0
        hands, last, saved, label, start_at = Gestures(), "", 0.0, "", time.monotonic()
        while _flag().exists():
            ok, frame = camera.read()
            if time.monotonic() - looked >= 2:  # another app taking it gives blocked pictures, not an error
                looked = time.monotonic()
                if app := holder():
                    raise RuntimeError(f"Close {app}, it is holding the webcam")
            if not ok:
                raise RuntimeError("the camera stopped giving pictures")
            now = time.monotonic()
            if (live := live_state()) is not None:
                # WHY no hand signs: a victory sign shown to Jarvis must not skip your song
                frames = frames or FrameOut()
                picture_file().unlink(missing_ok=True)
                if live["paused"]:
                    frames.clear()
                else:
                    frames.write(square_jpeg(frame))
                if now - saved >= 0.25:
                    saved = now
                    _status(gesture="")
                time.sleep(max(0.0, 0.1 - (time.monotonic() - now)))  # ten pictures a second
                continue
            if frames is not None:
                frames.close()
                frames = None
            small = cv2.cvtColor(cv2.resize(frame, (640, round(640 * frame.shape[0] / frame.shape[1]))), cv2.COLOR_BGR2RGB)
            found = finder.recognize_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=small), int((now - start_at) * 1000))
            label = found.gestures[0][0].category_name if found.gestures and found.gestures[0][0].score >= 0.6 else ""
            if action := hands.seen(label, now):
                last = action
                act(action)
            if now - saved >= 0.25:
                saved = now
                _write(picture_file(), cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
                _status(gesture=last)
            time.sleep(max(0.0, 0.1 - (time.monotonic() - now)))  # ten looks a second is plenty for a hand
    except Exception as err:
        app = holder()
        _status(error=f"Close {app}, it is holding the webcam" if app else str(err)[:160])
        return 1
    finally:
        if camera is not None:
            camera.release()
        if frames is not None:
            frames.close()
        picture_file().unlink(missing_ok=True)
    _status(at=0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
