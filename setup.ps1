# One-command setup for Jarvis on Windows.
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Safe to run again: it skips anything that is already done.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE). Read the error above." } }

Step "1/6 Looking for Python 3.12"
$pyExe = $null
$pyArgs = @()
# "py -3.12" is the Windows launcher; plain "python" is the fallback
foreach ($try in @(@("py", "-3.12"), @("python"))) {
    try {
        $extra = @($try | Select-Object -Skip 1)  # splatting an empty array passes nothing
        $version = & $try[0] @extra --version 2>&1
        if ("$version" -match "Python 3\.12") { $pyExe = $try[0]; $pyArgs = $extra; break }
    } catch { }
}
if (-not $pyExe) {
    throw "Python 3.12 not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this script again."
}
Write-Host "Found: $version"

Step "2/6 Creating the virtual environment (venv)"
if (-not (Test-Path ".\venv\Scripts\python.exe")) {
    & $pyExe @pyArgs -m venv venv
    Check "Creating venv"
} else {
    Write-Host "venv already exists, skipping."
}
$py = ".\venv\Scripts\python.exe"  # calling the venv's python directly means no Activate.ps1 / execution-policy problems

Step "3/6 Installing packages (a few minutes, the CUDA libraries are big)"
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements.txt
Check "pip install"

Step "4/6 Downloading the Piper voice (~60MB)"
$voice = if ($env:PIPER_VOICE) { $env:PIPER_VOICE } else { "en_GB-alan-medium" }
if (-not (Test-Path ".\voices\$voice.onnx")) {
    & $py -m piper.download_voices $voice --download-dir voices
    Check "Voice download"
} else {
    Write-Host "Voice already downloaded, skipping."
}

Step "5/6 Downloading the Whisper and wake-word models (Whisper is ~500MB, once only)"
& $py -c "from jarvis.config import WHISPER_MODEL; from faster_whisper.utils import download_model; download_model(WHISPER_MODEL); print('Whisper model ready:', WHISPER_MODEL)"
Check "Whisper download"
& $py -c "import openwakeword; openwakeword.utils.download_models(model_names=['hey_jarvis']); print('Wake word model ready')"
Check "Wake word download"

Step "6/6 Checking your .env file"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}
$hasKey = Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=\S+" -Quiet
if (-not $hasKey) {
    Write-Host ""
    Write-Host "ONE THING LEFT FOR YOU:" -ForegroundColor Yellow
    Write-Host "  1. Get a free key at https://aistudio.google.com/apikey"
    Write-Host "  2. Notepad is opening .env. Paste the key right after GEMINI_API_KEY= (no spaces, no quotes)."
    Write-Host "  3. Save (Ctrl+S) and close Notepad."
    Start-Process notepad.exe ".env"
} else {
    Write-Host "GEMINI_API_KEY is set."
}

Write-Host "`nSetup finished. Start Jarvis with:  .\run.ps1" -ForegroundColor Green
