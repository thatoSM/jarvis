"""The camera, off unless you turn it on. It is its own program (python -m jarvis.camera), so it never slows the voice.

Hand gestures, read on this PC by MediaPipe (free, processor only):
    open hand = stop talking    fist = mute / unmute    victory sign = next track    point up / thumb down = scroll up / down
It writes one small picture for the app's camera panel (data/camera.jpg, overwritten, removed when the camera goes off).
Nothing is recorded or sent anywhere. Only "look at this" questions send one picture to Gemini (jarvis/tools/camera_tool.py)."""
import importlib.util
import json
import os
import subprocess
import sys
import time

from . import config
from .winproc import NO_WINDOW

HOLD, COOLDOWN, SCROLL_EVERY = 0.6, 1.5, 0.5
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/latest/gesture_recognizer.task"
GESTURES = {"Open_Palm": "stop", "Closed_Fist": "mute", "Victory": "next", "Pointing_Up": "up", "Thumb_Down": "down"}
MISSING = "The camera parts are not installed yet. Open the app, press Camera and agree to the download."


def _flag():
    return config.DATA_DIR / "camera.on"


def status_file():
    return config.DATA_DIR / "camera.json"


def picture_file():
    return config.DATA_DIR / "camera.jpg"


def model_file():
    return config.DATA_DIR / "models" / "gesture_recognizer.task"


def installed() -> bool:
    return model_file().exists() and all(importlib.util.find_spec(m) is not None for m in ("mediapipe", "cv2"))


def missing() -> str:
    return "" if installed() else MISSING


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
    camera = None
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
            raise RuntimeError("I could not open a camera")
        hands, last, saved, label, start_at = Gestures(), "", 0.0, "", time.monotonic()
        while _flag().exists():
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("the camera stopped giving pictures")
            now = time.monotonic()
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
        _status(error=str(err)[:160])
        return 1
    finally:
        if camera is not None:
            camera.release()
        picture_file().unlink(missing_ok=True)
    _status(at=0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
