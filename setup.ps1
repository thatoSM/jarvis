# One-command setup for Jarvis on Windows.
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Safe to run again: it skips anything that is already done.
# Every failure stops with a red message that says what is wrong and the exact fix.
param([switch]$Offline)  # -Offline also checks Ollama and downloads the local model (optional, ~2.5GB)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($problem, $fix) {
    Write-Host ""
    Write-Host "SETUP STOPPED: $problem" -ForegroundColor Red
    Write-Host "HOW TO FIX:    $fix" -ForegroundColor Red
    Write-Host "Then run the same command again. Setup skips whatever is already done." -ForegroundColor Yellow
    exit 1
}
# Native programs don't throw in PowerShell, so every one is followed by a check of its exit code.
function Check($what, $fix) { if ($LASTEXITCODE -ne 0) { Fail "$what failed (exit code $LASTEXITCODE). The error is printed above." $fix } }
$noNet = "Check your internet connection (open any website), turn off a VPN if you use one, then try again."

Step "1/7 Looking for Python 3.12"
$pyExe = $null
$pyArgs = @()
$otherVersions = @()
# "py -3.12" is the Windows launcher; plain "python" is the fallback
foreach ($try in @(@("py", "-3.12"), @("python"))) {
    try {
        $extra = @($try | Select-Object -Skip 1)  # splatting an empty array passes nothing
        $version = & $try[0] @extra --version 2>&1
        if ("$version" -match "Python 3\.12") { $pyExe = $try[0]; $pyArgs = $extra; break }
        if ("$version" -match "^Python \d") { $otherVersions += "$version" }
    } catch { }
}
if (-not $pyExe) {
    $seen = if ($otherVersions) { "Only found: " + ($otherVersions -join ", ") + ". " } else { "" }
    Fail "Python 3.12 not found. $seen" ("Install Python 3.12 from https://www.python.org/downloads/release/python-3129/ " +
        "(tick 'Add python.exe to PATH' on the first screen), close and reopen PowerShell, then run setup again. " +
        "If you already installed it, turn off the Microsoft Store 'python.exe' app alias: Windows Settings > Apps > Advanced app settings > App execution aliases.")
}
Write-Host "Found: $version"

Step "2/7 Creating the virtual environment (venv)"
if (-not (Test-Path ".\venv\Scripts\python.exe")) {
    & $pyExe @pyArgs -m venv venv
    Check "Creating the venv" "Delete the venv folder if it exists, make sure the project folder is not read-only or inside OneDrive, then try again."
    if (-not (Test-Path ".\venv\Scripts\python.exe")) { Fail "The venv was created but venv\Scripts\python.exe is missing." "Delete the venv folder and run setup again." }
} else {
    Write-Host "venv already exists, skipping."
}
$py = ".\venv\Scripts\python.exe"  # calling the venv's python directly means no Activate.ps1 / execution-policy problems

Step "3/7 Installing packages (a few minutes, the CUDA libraries are big)"
& $py -m pip install --upgrade pip --quiet
Check "Upgrading pip" $noNet
& $py -m pip install -r requirements.txt
Check "Installing the packages in requirements.txt" ($noNet + " If the error mentions 'Microsoft Visual C++', install the 'Build Tools for Visual Studio' from https://visualstudio.microsoft.com/visual-cpp-build-tools/ and retry. If it says 'No space left', free some disk space (you need about 5GB).")

Step "4/7 Downloading the Piper voice (~60MB)"
$voice = if ($env:PIPER_VOICE) { $env:PIPER_VOICE } else { "en_GB-alan-medium" }
if (-not (Test-Path ".\voices\$voice.onnx")) {
    # piper_tts is the current module name; "piper" is the old one
    & $py -m piper_tts.download_voices $voice --download-dir voices
    if ($LASTEXITCODE -ne 0) { & $py -m piper.download_voices $voice --download-dir voices }
    Check "Downloading the voice $voice" $noNet
    if (-not (Test-Path ".\voices\$voice.onnx")) { Fail "The voice download finished but voices\$voice.onnx is not there. Is '$voice' a real Piper voice name?" "Unset PIPER_VOICE (or use en_GB-alan-medium) and run setup again." }
} else {
    Write-Host "Voice already downloaded, skipping."
}

Step "4b/7 Optional Kokoro voice"
# Piper (step 4) is the default voice. Kokoro is opt-in, so this only runs when you asked for it with TTS_ENGINE=kokoro.
$wantKokoro = ($env:TTS_ENGINE -eq "kokoro") -or ((Test-Path ".env") -and (Select-String -Path ".env" -Pattern "^\s*TTS_ENGINE\s*=\s*kokoro" -Quiet))
if (-not $wantKokoro) {
    Write-Host "Skipped (Piper is the default voice). To try Kokoro: put TTS_ENGINE=kokoro in .env and run .\setup.ps1 again."
} else {
    # Nothing here stops setup: if Kokoro can't be set up, Jarvis uses the Piper voice from step 4 and says so.
    & $py -m pip install -r requirements-kokoro.txt
    if ($LASTEXITCODE -ne 0) { Write-Host "Installing the Kokoro package failed (error above). Jarvis will use Piper instead." -ForegroundColor Yellow; $global:LASTEXITCODE = 0 }
    $espeak = (Get-Command espeak-ng -ErrorAction SilentlyContinue) -or (Test-Path "$env:ProgramFiles\eSpeak NG\espeak-ng.exe") -or (Test-Path "${env:ProgramFiles(x86)}\eSpeak NG\espeak-ng.exe")
    if (-not $espeak) {
        Write-Host "espeak-ng is not installed (Kokoro uses it for unusual words). Optional but recommended. Install it with:" -ForegroundColor Yellow
        Write-Host "    winget install eSpeak-NG.eSpeak-NG" -ForegroundColor Yellow
        Write-Host "  If winget says it can't find it, download and run the espeak-ng .msi from https://github.com/espeak-ng/espeak-ng/releases" -ForegroundColor Yellow
        Write-Host "  Then close and reopen PowerShell. (Setup carries on without it.)" -ForegroundColor Yellow
    } else {
        Write-Host "espeak-ng found."
    }
    & $py -m jarvis.voices  # downloads the model (~330MB)
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Kokoro could not be set up (error above). Jarvis will use the Piper voice instead. Retry later with: .\setup.ps1" -ForegroundColor Yellow
        $global:LASTEXITCODE = 0
    }
}

Step "5/7 Downloading the Whisper, wake-word and speaker models (large-v3-turbo ~1.6GB plus small.en ~500MB, once only)"
& $py -c "from jarvis.config import whisper_models; from faster_whisper.utils import download_model; [(download_model(m), print('Whisper model ready:', m)) for m in whisper_models()]"
Check "Downloading the Whisper models" ($noNet + " large-v3-turbo is about 1.6GB; if it keeps stopping halfway just run .\setup.ps1 again (it resumes). To skip it, put WHISPER_DEVICE=cpu in .env.")
& $py -c "import openwakeword; openwakeword.utils.download_models(model_names=['hey_jarvis']); print('Wake word model ready')"
Check "Downloading the wake word model" $noNet
& $py -c "from jarvis import speakerid; print('Speaker model ready:', speakerid.ensure_model())"
if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: the speaker model (26MB, for the speaker lock) did not download. Jarvis still works but answers any voice. Check the internet (it comes from github.com) and run .\setup.ps1 again." -ForegroundColor Yellow }

# PC and browser control: Windows-MCP (MIT) runs in its own Python through uv (about 100MB, once). Optional: without it Jarvis only loses the pc_* tools.
Write-Host "Preparing PC control (Windows-MCP)..."
& $py -c "from jarvis import config; import sys; sys.exit(0 if config.PC_CONTROL else 3)"
if ($LASTEXITCODE -eq 0) {
    $ver = & $py -c "from jarvis import config; print(config.PC_MCP_VERSION)"
    & $py -m uv tool run "windows-mcp==$ver" --help | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: could not prepare Windows-MCP (PC control). Jarvis still works without it. Check the internet and run .\setup.ps1 again, or set PC_CONTROL=0 in .env." -ForegroundColor Yellow } else { Write-Host "PC control ready." }
}

Step "6/7 Checking your .env file"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}
$hasKey = Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=\S+" -Quiet
if (-not $hasKey) {
    Write-Host "GEMINI_API_KEY is empty. Notepad is opening .env so you can paste it." -ForegroundColor Yellow
    Start-Process notepad.exe ".env"
} else {
    Write-Host "GEMINI_API_KEY is set."
}

if ($Offline) {
    Step "Optional: offline mode (Ollama + local model)"
    $model = if ($env:OLLAMA_MODEL) { $env:OLLAMA_MODEL } else { "llama3.2:3b" }
    $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $ollama -and (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
    if (-not $ollama) {
        Fail "Ollama is not installed (needed for offline mode)." ("Install it free: run  winget install Ollama.Ollama  or download https://ollama.com/download/OllamaSetup.exe, " +
            "finish the installer, close and reopen PowerShell, then run  .\setup.ps1 -Offline  again.")
    }
    Write-Host "Found Ollama: $ollama"
    & $ollama pull $model
    Check "Downloading the model $model" ($noNet + " Is Ollama running? Open the Ollama app from the Start menu. Is '$model' spelled right (see https://ollama.com/library)?")
    Write-Host "Model ready: $model. Start offline mode with  .\run.ps1 -Mode text -Offline"
} else {
    Write-Host "`n(Optional offline mode, a local model with no internet: run  .\setup.ps1 -Offline )"
}

Step "7/7 Final check (python -m jarvis.doctor)"
& $py -m jarvis.doctor
$doctorFailed = $LASTEXITCODE -ne 0

Write-Host ""
if ($doctorFailed) {
    Write-Host "SETUP NOT FINISHED: fix the [FAIL] lines above, then run setup again (or just: .\venv\Scripts\python.exe -m jarvis.doctor)." -ForegroundColor Red
    exit 1
}
Write-Host "Setup finished. Start Jarvis with:  .\run.ps1  (say hey jarvis; .\run.ps1 -Menu to pick a mode)" -ForegroundColor Green
