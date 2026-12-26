# Your own wake word

The standard "hey jarvis" model never heard you. This trains one on your voice and your room. Everything is free.
Your recordings are never put in this repository. They leave your PC only for the upload in step 3, to a **private**
Kaggle dataset that you can delete afterwards.

## 1. Record (about 12 minutes)

1. Open PowerShell in the Jarvis folder.
2. Run `.\run.ps1 -Mode wakeword`
3. Say "hey <name>" each time it asks (30 times).
4. Turn the TV on as usual and stay quiet for 10 minutes. Ordinary talk from other people is good.
5. It prints the path of `wake-recordings.zip`.

## 2. Make a Kaggle account (once)

1. Go to https://www.kaggle.com and sign up.
2. Click your picture, **Settings**, and verify your phone number. Without this there is no free GPU and no internet.

## 3. Upload and train (about 30 to 60 minutes, you only wait)

1. On Kaggle click **Create**, then **New Dataset**. Drag in `wake-recordings.zip`. Keep it **Private**. Click **Create**.
2. Click **Create**, then **New Notebook**.
3. On the right: **Add Input**, pick your dataset.
4. On the right, under **Session options**: Accelerator = **GPU T4 x2**, Internet = **on**.
5. Paste this into the first cell and press the play button:

   ```
   !git clone -q --depth 1 https://github.com/thatoSM/jarvis
   !python jarvis/tools/train_wake.py
   ```

6. When it says "Download this file", open **Output** on the right and download `hey_<name>.zip`.

## 4. Install and test

1. `.\run.ps1 -Mode wakeword -Install "$HOME\Downloads\hey_jarvis.zip"` (use your file's name).
   It prints how many of your recordings the old and the new model hear.
2. Restart Jarvis.
3. TV test: turn the TV on, do not call him, run `.\run.ps1 -Mode wakeword -Soak 120`. The target is 0 false wakes.
4. Call him 10 times from where you normally sit. The target is 10 out of 10.
5. Worse than before? `.\run.ps1 -Mode wakeword -Remove`

A model belongs to one name. After changing the name, record and train again.
Trained models are for personal, non-commercial use (see THIRD_PARTY.md).
