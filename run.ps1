# Start Jarvis. Examples:
#   .\run.ps1                 shows a menu
#   .\run.ps1 -Mode text      typed chat
#   .\run.ps1 -Mode voice     hold F9 to talk
#   .\run.ps1 -Mode wake      say "hey jarvis"
#   .\run.ps1 -Mode tests     run the offline tests (no key or mic needed)
#   .\run.ps1 -Mode doctor    check that everything is installed and say how to fix what is not
# Add -Mute for no speech, -New to forget the saved chat history.
param(
    [ValidateSet("", "text", "voice", "wake", "tests", "latency", "doctor")]
    [string]$Mode = "",
    [switch]$Mute,
    [switch]$New
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".\venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "No venv yet. Run setup first:  powershell -ExecutionPolicy Bypass -File .\setup.ps1" -ForegroundColor Yellow
    exit 1
}

if (-not $Mode) {
    Write-Host "Jarvis menu"
    Write-Host "  1) Text chat"
    Write-Host "  2) Voice (hold F9 to talk)"
    Write-Host "  3) Wake word (say 'hey jarvis')"
    Write-Host "  4) Run offline tests"
    Write-Host "  5) Show latency summary"
    switch (Read-Host "Pick 1-5") {
        "1" { $Mode = "text" }
        "2" { $Mode = "voice" }
        "3" { $Mode = "wake" }
        "4" { $Mode = "tests" }
        "5" { $Mode = "latency" }
        default { Write-Host "Not a valid choice."; exit 1 }
    }
}

if ($Mode -eq "doctor") {
    & $py -m jarvis.doctor
    exit $LASTEXITCODE
}

if ($Mode -eq "tests") {
    & $py -m unittest discover tests -v
    exit $LASTEXITCODE
}

# Modes that talk to Gemini need the key; --latency does not.
if ($Mode -ne "latency") {
    $hasKey = (Test-Path ".env") -and (Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=\S+" -Quiet)
    if (-not $hasKey) {
        Write-Host "GEMINI_API_KEY is empty. Open .env in Notepad, paste your key after the = sign, save, and try again." -ForegroundColor Yellow
        Start-Process notepad.exe ".env"
        exit 1
    }
}

$flags = @()
if ($Mode -eq "voice") { $flags += "--voice" }
if ($Mode -eq "wake") { $flags += "--wake" }
if ($Mode -eq "latency") { $flags += "--latency" }
if ($Mute) { $flags += "--mute" }
if ($New) { $flags += "--new" }

& $py -m jarvis @flags
