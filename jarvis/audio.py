"""Push-to-talk recording: hold a key to record, release to stop."""
import numpy as np
import sounddevice as sd
from pynput import keyboard

SAMPLE_RATE = 16000  # Whisper expects 16 kHz mono
MIN_SECONDS = 0.3  # ignore accidental taps


def record_while_held(key=keyboard.Key.f9) -> np.ndarray:
    """Block until `key` is pressed, record until it is released, return the audio."""
    pressed = False
    released = False

    def on_press(k):
        nonlocal pressed
        if k == key:
            pressed = True

    def on_release(k):
        nonlocal released
        if k == key and pressed:
            released = True
            return False  # stops the listener

    chunks = []

    def on_audio(indata, frames, time, status):
        if pressed:
            chunks.append(indata.copy())

    with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=on_audio):
            listener.join()

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    audio = np.concatenate(chunks).flatten()
    return audio if len(audio) >= MIN_SECONDS * SAMPLE_RATE else np.zeros(0, dtype=np.float32)
