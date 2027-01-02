# Third-party software, models and voices

Jarvis's own code is GPL-3.0 (see `LICENSE`). None of the models or voices below are stored in this repository: your PC downloads them.

## Non-commercial limits (read this first)

| Part | Terms |
|---|---|
| openWakeWord "hey jarvis" model (by David Scripka) | CC BY-NC-SA 4.0: credit, share alike, **no commercial use**. [Source](https://github.com/dscripka/openWakeWord) |
| Piper voice `en_GB-alan-medium` (default) | The model card says **not licensed for commercial use**; dataset "Copyright 2022 Mycroft AI, All Rights Reserved". [Model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/alan/medium/MODEL_CARD) |
| Piper voice `en_GB-alba-medium` (downloaded only if you pick a female voice) | Stock voice from [piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_GB/alba/medium); dataset terms not checked, so read the model card before any commercial use |

So Jarvis as set up by default is for personal, non-commercial use.

## Models

| Model | Licence |
|---|---|
| openWakeWord code | Apache-2.0 |
| Whisper `large-v3-turbo` (mobiuslabsgmbh), `small.en`, `tiny.en`, `base.en` (Systran) | MIT |
| Silero VAD | MIT |
| WeSpeaker ResNet34 VoxCeleb (speaker lock) | CC BY 4.0 (WeSpeaker / VoxCeleb) |
| `llama3.2:3b` (optional, offline mode) | Llama 3.2 Community License. Built with Llama. |
| `qwen3.5:4b` (optional, offline mode) | Apache 2.0 |
| Simple English Wikipedia ZIM by Kiwix (optional, asked before download) | Text CC BY-SA 4.0 |
| `libzim` Python package (optional, installed only with the encyclopedia) | GPL-3.0-or-later |
| `nomic-embed-text` (optional, notes search) | Apache-2.0 |
| Kokoro-82M (optional voice) | Apache-2.0 |
| Gemini (online service, not downloaded) | Google's API terms |
| Groq (online service, optional backup brain) | Groq's API terms |
| Your own wake model (`tools/train_wake.py`) | Trained with openWakeWord's public features (CC BY-NC-SA 4.0) and the Piper `libritts_r` voice (CC BY 4.0): personal, non-commercial use |

## News watches (online services, nothing downloaded into the project)
| Source | Terms |
|---|---|
| Google News RSS | Google allows its feeds for personal, non-commercial use only; each headline links to its publisher |
| GDELT DOC 2.0 API | Free and open; credit [the GDELT Project](https://www.gdeltproject.org/) |

## Python packages

| Package | Licence |
|---|---|
| google-genai, sherpa-onnx | Apache-2.0 |
| playwright (browser agent) | Apache-2.0 |
| python-chess (`chess`, chess coach) | GPL-3.0 |
| pywebview (the Jarvis app window) | BSD-3-Clause |
| pycaw, comtypes (volume control) | MIT |
| livekit (only its WebRTC echo canceller) | Apache-2.0 |
| Exo 2 and Rajdhani fonts (in `jarvis/app/fonts/`, the app's text) | SIL Open Font License 1.1, see `jarvis/app/fonts/OFL.txt` |
| three.js r128 (in `jarvis/app/`, the app's 3D view) | MIT, see `jarvis/app/three.LICENSE` |
| mediapipe, OpenCV (optional camera, `requirements-camera.txt`), MediaPipe gesture model | Apache-2.0 |
| Earth day and night pictures `jarvis/app/earth/day_2k.webp`, `night_2k.webp` (NASA Blue Marble Next Generation and Black Marble, as built in HoloLab) | NASA imagery, free with credit |
| Earth water map `jarvis/app/earth/wat_2k.webp` (OpenStreetMap land and water, through NASA GIBS) | ODbL, (c) OpenStreetMap contributors |
| Earth relief and clouds `jarvis/app/earth/brc_2k.jpg` (AWS Terrain Tiles; NOAA-20 VIIRS clouds of one day, through NASA GIBS) | Attribution per tilezen/joerd; GIBS acknowledgement |
| Stockfish (program, downloaded only if you run `-Mode chess-setup`) | GPL-3.0 |
| piper-tts | GPL-3.0-or-later |
| pynput, pystray | LGPL-3.0 |
| faster-whisper, ctranslate2, ddgs, sounddevice, silero-vad-lite, onnxruntime, mcp | MIT |
| uv | MIT or Apache-2.0 |
| openwakeword | Apache-2.0 |
| python-dotenv, psutil | BSD-3-Clause |
| numpy | BSD-3-Clause and other permissive licences |
| pillow | MIT-CMU |
| nvidia-cublas-cu12, nvidia-cudnn-cu12 | NVIDIA proprietary licence |
| kokoro (optional) | Apache-2.0 |
| torch (optional, with kokoro) | BSD and other permissive licences |

## Other software

| Software | Licence |
|---|---|
| three.js (copied into `jarvis/avatar_web/vendor/`) | MIT, see `LICENSE-three.txt` there |
| Windows-MCP (downloaded on first PC task) | MIT |
| espeak-ng (optional, you install it) | GPL-3.0-or-later |
| Ollama (optional, you install it) | MIT |

Licences were read from PyPI and each project's own page. Packages that these pull in are not listed.
