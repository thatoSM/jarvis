# Your Android phone and Jarvis

**Set up (once).** You download Google's "SDK Platform-Tools" from developer.android.com yourself and unzip it; add that folder to Path.

1. On the phone: Settings > About phone > tap **Build number** seven times.
2. Settings > System > Developer options > turn on **USB debugging** (or **Wireless debugging**).
3. USB: plug in the cable and tap **Allow** on the phone. Wireless: Wireless debugging > Pair device with pairing code, then in PowerShell `adb pair IP:PORT`, then `adb connect IP:PORT`.
4. Check: `adb devices` must list the phone. Say "turn on phone", then "phone status".

**Turn it off again.** Developer options > turn off USB/Wireless debugging, and tap **Revoke USB debugging authorizations**.

**What works if your phone allows it:** battery, storage, memory, Android version and security update date; volume, brightness, do not disturb, open an app, type text on the phone.

**Not possible or not built:** ringing the phone, screen time per app, the time of the last update check, and copying text from the phone (Android does not let debugging read the clipboard).
**Never:** reading messages, photos or notifications; installing, deleting, unlocking or changing security settings.
