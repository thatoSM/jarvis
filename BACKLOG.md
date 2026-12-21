# Backlog

Ideas that cannot be done with free software alone. Nothing here is built yet.

## Wi-Fi sensing with an ESP32 CSI board

- **What it is:** an ESP32 board reports Wi-Fi channel state information (CSI). Software can turn changes in that signal into "someone is in the room" or "someone moved", with no camera.
- **Why it is here:** it needs hardware you do not have yet, so it is not built.
- **Approximate cost:** about R150 to R350 for one ESP32 dev board (ESP32 or ESP32-S3) from a South African electronics shop, plus a USB cable you probably own. Two boards (one sender, one receiver) is the usual setup, so budget about R300 to R700. The prices are an estimate, check the shop before buying. The software (Espressif's esp-csi examples and Python) is free.
- **What it would add to Jarvis:** room presence ("is anyone home") and rough motion detection, without a camera. It could wake or sleep Jarvis, or drive simple automations. It would not identify people.
- **Offline-first:** it needs only your own Wi-Fi router, no internet.

## From the PC log (not started)
- Text/Whisper path: tools slower than 5 s do not say "still working" and are not given up at 25 s (only Live does).
- Screen reading speaks only after the whole JSON answer; streaming the first sentence needs a different prompt format.
- winhide.py (hide by class) is now only a backup; confirm on Windows 11 with Windows Terminal as default that no console appears at all.
