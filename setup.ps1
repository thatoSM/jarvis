# One-command setup for Jarvis on Windows.
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Safe to run again: it skips anything that is already done.
# Every failure stops with a red message that says what is wrong and the exact fix.
# -Offline adds the Offline pack (graphics card files, big Whisper model, local model, encyclopedia). -Online never asks.
# -InstallOllama gets the free Ollama app if the Offline pack needs it. -Model picks the local model (JarvisSetup.exe uses both).
param([switch]$Offline, [switch]$Online, [switch]$InstallOllama, [ValidateSet("", "qwen3.5:4b", "llama3.2:3b")][string]$Model = "")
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
# Somebody sits in front of this window, or left their answers in a file
$guided = $env:JARVIS_SETUP_ANSWERS -or (-not $env:CI -and -not [Console]::IsInputRedirected)
# Download an installer, check who signed it, run it, and give back its exit code
function Install-Signed($url, $signer, $options, [switch]$Admin, [switch]$LeaveRunning) {
    $file = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetFileName($url))
    $ProgressPreference = "SilentlyContinue"  # the progress bar makes the download many times slower
    try {
        Invoke-WebRequest $url -OutFile $file -UseBasicParsing
        $signed = Get-AuthenticodeSignature $file
        if ($signed.Status -ne "Valid" -or $signed.SignerCertificate.Subject -notmatch $signer) { throw "the download is not signed by $signer" }
        $how = if ($Admin) { @{ Verb = "RunAs" } } else { @{} }
        if (-not $LeaveRunning) { return (Start-Process $file -ArgumentList $options -Wait -PassThru @how).ExitCode }
        # -Wait also waits for every program the installer starts, and Ollama's starts an app that never ends
        $process = Start-Process $file -ArgumentList $options -PassThru @how
        $null = $process.Handle  # without this Windows PowerShell loses the exit code
        $process.WaitForExit()
        return $process.ExitCode
    } finally { Remove-Item $file -ErrorAction SilentlyContinue }
}
$noNet = "Check your internet connection (open any website), turn off a VPN if you use one, then try again."

Step "1/7 Looking for Python 3.12"
$pyExe = $null
$pyArgs = @()
$otherVersions = @()
$ownPython = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"  # where python.org's installer puts it
foreach ($round in 1, 2) {
    # "py -3.12" is the Windows launcher; plain "python" is the fallback
    foreach ($try in @(@("py", "-3.12"), @("python"), @($ownPython))) {
        try {
            $extra = @($try | Select-Object -Skip 1)  # splatting an empty array passes nothing
            $version = & $try[0] @extra --version 2>&1
            if ("$version" -match "Python 3\.12") { $pyExe = $try[0]; $pyArgs = $extra; break }
            if ("$version" -match "^Python \d") { $otherVersions += "$version" }
        } catch { }
    }
    if ($pyExe -or $round -eq 2) { break }
    Write-Host "Not found. Installing it from python.org, for your user only (about 27 MB). Other Python versions are left alone."
    try {
        $code = Install-Signed "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" "Python Software Foundation" `
            "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Shortcuts=0"
        if ($code -ne 0) { Write-Host "The Python installer stopped with code $code." -ForegroundColor Yellow }
    } catch { Write-Host "Python could not be installed: $($_.Exception.Message)" -ForegroundColor Yellow }
}
if (-not $pyExe) {
    $seen = if ($otherVersions) { "Only found: " + ($otherVersions -join ", ") + ". " } else { "" }
    Fail "Python 3.12 not found. $seen" ("Install Python 3.12 from https://www.python.org/downloads/release/python-31210/ " +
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

# Every part and its size, before anything big is downloaded (jarvis/packs.py needs no packages)
Write-Host ""
& $py -m jarvis.packs plan
& $py -m jarvis.packs wants-offline
$hadOffline = $LASTEXITCODE -eq 0
$global:LASTEXITCODE = 0
if (-not $Offline -and -not $Online -and -not $hadOffline -and $guided -and -not $env:JARVIS_SETUP_ANSWERS) {
    $Offline = (Read-Host "Add the Offline pack too? [y/N]") -match "^\s*y"
}
if ($Offline) {
    # checked before any download, so you don't wait and then find out
    $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $ollama -and (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
    if (-not $ollama -and $InstallOllama) {
        Write-Host "Installing the free Ollama app from ollama.com, for your user only (a download of about 1 GB or more)."
        try {
            $code = Install-Signed "https://ollama.com/download/OllamaSetup.exe" "Ollama" "/VERYSILENT /NORESTART /SUPPRESSMSGBOXES" -LeaveRunning
            if ($code -ne 0) { Write-Host "The Ollama installer stopped with code $code." -ForegroundColor Yellow }
        } catch { Write-Host "Ollama could not be installed: $($_.Exception.Message)" -ForegroundColor Yellow }
        if (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe") { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
    }
    if (-not $ollama) {
        Fail "Ollama is not installed (needed for the Offline pack)." ("Install it free: run  winget install Ollama.Ollama  or download https://ollama.com/download/OllamaSetup.exe, " +
            "finish the installer, close and reopen PowerShell, then run  .\setup.ps1 -Offline  again.")
    }
    Write-Host "Found Ollama: $ollama"
} elseif ($hadOffline) {
    Write-Host "Offline pack files are already on this PC: keeping and using them (nothing is removed)."
} else {
    & $py -m jarvis.packs online  # remembers the choice, so nothing later promises offline chat
}

# The speech libraries need Microsoft's C++ files. Most PCs have them; a freshly installed Windows does not.
if (-not (Test-Path "$env:SystemRoot\System32\msvcp140.dll")) {
    Write-Host "Installing Microsoft's Visual C++ files (about 25 MB). Windows asks for permission: click Yes."
    try { $code = Install-Signed "https://aka.ms/vs/17/release/vc_redist.x64.exe" "Microsoft Corporation" "/install /quiet /norestart" -Admin } catch { $code = $_.Exception.Message }
    if (-not (Test-Path "$env:SystemRoot\System32\msvcp140.dll")) { Fail "Microsoft's Visual C++ files did not install ($code)." "Download and run https://aka.ms/vs/17/release/vc_redist.x64.exe" }
}

Step "3/7 Installing packages (about 0.9 GB, a few minutes)"
& $py -m pip install --upgrade pip --quiet
Check "Upgrading pip" $noNet
& $py -m pip install -r requirements.txt
Check "Installing the packages in requirements.txt" ($noNet + " If the error mentions 'Microsoft Visual C++', install the 'Build Tools for Visual Studio' from https://visualstudio.microsoft.com/visual-cpp-build-tools/ and retry. If it says 'No space left', free some disk space (you need about 3GB).")

Step "4/7 Downloading the Piper voice (about 60 MB)"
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

Step "5/7 Downloading the Whisper (about 0.5 GB), subtitle (80 MB), wake-word (10 MB) and speaker (26 MB) models, once only"
& $py -c "from jarvis import config; from faster_whisper.utils import download_model; [(download_model(m), print('Whisper model ready:', m)) for m in config.whisper_models() + ([config.CAPTION_MODEL] if config.CAPTION_PARTIALS else [])]"
Check "Downloading the Whisper models" ($noNet + " If it keeps stopping halfway just run .\setup.ps1 again (it resumes).")
& $py -c "import openwakeword; openwakeword.utils.download_models(model_names=['hey_jarvis']); print('Wake word model ready')"
Check "Downloading the wake word model" $noNet
& $py -c "from jarvis import speakerid; print('Speaker model ready:', speakerid.ensure_model())"
if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: the speaker model (26MB, for the speaker lock) did not download. Jarvis still works but answers any voice. Check the internet (it comes from github.com) and run .\setup.ps1 again." -ForegroundColor Yellow }

# PC and browser control: Windows-MCP (MIT) runs in its own Python through uv (about 450 MB, once). Optional: without it Jarvis only loses the pc_* tools.
Write-Host "Preparing PC control (Windows-MCP, about 450 MB)..."
& $py -c "from jarvis import config; import sys; sys.exit(0 if config.PC_CONTROL else 3)"
if ($LASTEXITCODE -eq 0) {
    $ver = & $py -c "from jarvis import config; print(config.PC_MCP_VERSION)"
    & $py -m uv tool run "windows-mcp==$ver" --help | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: could not prepare Windows-MCP (PC control). Jarvis still works without it. Check the internet and run .\setup.ps1 again, or set PC_CONTROL=0 in .env." -ForegroundColor Yellow } else { Write-Host "PC control ready." }
}

Step "6/7 Your settings"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}
if ($Model) { & $py -c "import sys; from jarvis import firstrun; firstrun.set_env('OLLAMA_MODEL', sys.argv[1])" $Model }
if ($guided) {
    # Asks only what is still missing. It never overwrites an answer you gave before.
    & $py -m jarvis.firstrun
}
if (Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=\S+" -Quiet) { Write-Host "GEMINI_API_KEY is set." }
else { Write-Host "GEMINI_API_KEY is empty. To add it:  powershell -ExecutionPolicy Bypass -File .\run.ps1 -Mode setup" -ForegroundColor Yellow }

if ($Offline) {
    Step "Offline pack (each part says its size before it downloads)"
    & $py -c "from jarvis import ollama_api; ollama_api.start(60)"  # downloading a model needs Ollama running
    & $py -m jarvis.packs install
    Check "Installing the Offline pack" ($noNet + " Is Ollama running? Open the Ollama app from the Start menu. Finished parts are skipped next time.")
} elseif (-not $hadOffline) {
    Write-Host "`n(Online-only install. To answer without internet later:  .\setup.ps1 -Offline  or the app's Storage page.)"
}

Step "7/7 Final checks"
Write-Host "Offline check (the internet is blocked for this check only)..."
& $py -m jarvis.firstrun --offline-check
& $py -m jarvis.doctor
$doctorFailed = $LASTEXITCODE -ne 0

Write-Host ""
if ($doctorFailed) {
    Write-Host "SETUP NOT FINISHED: fix the [FAIL] lines above, then run setup again (or just: .\venv\Scripts\python.exe -m jarvis.doctor)." -ForegroundColor Red
    exit 1
}
# Asked only of a person at the keyboard, and only while it is not installed yet
if (-not $env:CI -and -not [Console]::IsInputRedirected -and -not (Get-ScheduledTask -TaskName "Jarvis autostart" -ErrorAction SilentlyContinue)) {
    if ((Read-Host "Start Jarvis by itself when you log in, with no window? (y/n)") -match "^\s*y") {
        & powershell -NoProfile -ExecutionPolicy Bypass -File .\install-autostart.ps1
        if ($LASTEXITCODE -ne 0) { Write-Host "Not installed. Everything else is; try again later with .\install-autostart.ps1" -ForegroundColor Yellow }
    }
}
Write-Host "Setup finished. Start him with these two lines:" -ForegroundColor Green
Write-Host "    cd '$PSScriptRoot'"
Write-Host "    powershell -ExecutionPolicy Bypass -File .\run.ps1"
