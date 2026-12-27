# Start Jarvis. Examples:
#   .\run.ps1                 wake word mode: say "hey jarvis" (the default)
#   .\run.ps1 -Menu           shows the old pick-a-mode menu
#   .\run.ps1 -Mode text      typed chat
#   .\run.ps1 -Mode voice     hold F9 to talk
#   .\run.ps1 -Mode wake      say "hey jarvis"
#   .\run.ps1 -Mode tests     run the offline tests (no key or mic needed)
#   .\run.ps1 -Mode wakeword  teach him how YOU say his wake word (WAKEWORD.md): records; -Install <zip> uses the trained model; -Soak 120 counts false wakes; -Remove
#   .\run.ps1 -Mode words     the names and words he listens for; -Add "one, two" adds yours
#   .\run.ps1 -Mode selfcheck  microphone, wake word, Gemini, offline model, disk: the daily check, printed
#   .\run.ps1 -Mode hearme   read 30 sentences into your mic; data\hearme\REPORT.md says what he hears wrong and why (-Again, -Delete)
#   .\run.ps1 -Mode chess-setup   download the official Stockfish so chess positions can be checked (asks first)
#   .\run.ps1 -Mode cleanlog  delete speech heard before "hey jarvis" from old logs (asks first)
#   .\run.ps1 -Mode apps      how many of your installed apps Jarvis finds by name (opens nothing)
#   .\run.ps1 -Mode realtest  80 spoken requests checked on your PC, under 20 minutes (-Unseen: 30 requests in apps with no special code); report in data\realtest\REPORT.md
#   .\run.ps1 -Mode setup     the guided setup again: key, names, microphone, voices (Enter keeps what you have)
#   .\run.ps1 -Mode doctor    check that everything is installed and say how to fix what is not
#   .\run.ps1 -Mode bench     speed test of Gemini vs Ollama (speech end -> first sound); plays sound
#   .\run.ps1 -Mode dashboard  scan this PC and print the full system report (no key, mic or speakers needed)
#   .\run.ps1 -Dashboard        speak the short system summary once, when Jarvis is ready (autostart does this)
#   .\run.ps1 -Mode enrol     teach Jarvis your voice (about 2 minutes): afterwards only YOUR voice is answered, not the TV
#   .\run.ps1 -Mode checkall  checks mic, wake word, Live, stop, subtitles, screen reading and PC control; writes data\CHECK.md (close your documents; plays sounds, takes over the mouse for a minute)
#   .\run.ps1 -Mode mic      list microphones, measure each one (voice vs room noise) and use the best
#   .\run.ps1 -Mode selftest  Jarvis walks you through every real-life situation out loud and saves a log to paste back
#   .\run.ps1 -Mode humantest  made-up people talk to the real pipeline from audio files (-Quick = 10 min, -NoiseMinutes 60, -Brain real)
#   .\run.ps1 -Mode scorecard    is he finished? 10 points, PASS, FAIL or UNPROVEN (-Seen "1,8" = I tried those and they were good; -Since "2026-12-26 18:00")
#   .\run.ps1 -Mode realcheck    real brain: ten jobs on real websites and 40 ways of (not) ending a conversation
#   .\run.ps1 -Mode browsertest  ten browser jobs on practice pages (-Brain real = the free Gemini model plans them); report in data\humantest\BROWSER.md
#   .\run.ps1 -Mode pcbench   PC control benchmark: 20 real tasks x 3 runs (-Brain real = Gemini text plans, -Brain live = spoken to Gemini Live; default = scripted, no key; -Runs 1, -Only calc_add); it takes over mouse and keyboard for about 15 minutes
#   .\run.ps1 -Mode voices   plays a short sample of every Gemini Live voice (-Gender female|male, -Voice Kore,Puck, -Extended); changes nothing
#   .\run.ps1 -Mode setvoice -Voice Kore   saves LIVE_VOICE=Kore in .env (until you do this, the voice stays as it is)
#   .\run.ps1 -Mode roomtest   plays test clips through YOUR speakers while Jarvis listens on YOUR mic (about 10 minutes, plays sound)
# Add -Mute for no speech, -New to forget the saved chat history,
# Barge-in (talking over Jarvis stops him) is ON by default in wake mode; -NoBargeIn turns it off for one run (-BargeIn still works and does the same as the default),
# -Backchannel (with -Mode wake) for a quiet "mm-hm" while you talk for a long time,
# -Avatar to open the optional face window (HoloLab guide, lip-synced to his voice),
# -NoLive to skip Gemini Live and always use Whisper (the offline ears) for this run,
# -Offline to use the local Ollama model first (Gemini only if Ollama is not running).
param(
    [ValidateSet("", "text", "voice", "wake", "tests", "latency", "setup", "doctor", "bench", "selftest", "dashboard", "humantest", "roomtest", "enrol", "mic", "checkall", "pcbench", "voices", "setvoice", "daily30", "offlinetest", "offline40", "modelbench", "encyclopedia", "apps", "realtest", "hearme", "chess-setup", "cleanlog", "browsertest", "realcheck", "scorecard", "wakeword", "words", "selfcheck")]
    [string]$Mode = "",
    [switch]$Menu,
    [switch]$Mute,
    [switch]$New,
    [switch]$Offline,
    [switch]$NoLive,
    [switch]$BargeIn,
    [switch]$NoBargeIn,
    [switch]$Failed,
    [switch]$Unseen,
    [switch]$Noise,
    [switch]$Backchannel,
    [switch]$Avatar,
    [switch]$Dashboard,
    [switch]$Quick,
    [switch]$NoiseOnly,
    [double]$NoiseMinutes = 10,
    [ValidateSet("stub", "real", "live")][string]$Brain = "stub",
    [int]$Runs = 3,
    [string]$Only = "",
    [string]$Voice = "",
    [string]$Since = "",
    [string]$Install = "",
    [double]$Soak = 0,
    [switch]$Remove,
    [string]$Add = "",
    [string]$Seen = "",
    [ValidateSet("", "male", "female")][string]$Gender = "",
    [switch]$Extended,
    [switch]$Again,
    [switch]$Delete
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".\venv\Scripts\python.exe"
# Test modes run through jarvis.testmode, which closes everything they opened, also after Ctrl+C
if (-not (Test-Path $py)) {
    Write-Host "No venv yet. Run setup first:  powershell -ExecutionPolicy Bypass -File .\setup.ps1" -ForegroundColor Yellow
    exit 1
}

if ($Menu -and -not $Mode) {
    Write-Host "Jarvis menu"
    Write-Host "  1) Text chat"
    Write-Host "  2) Voice (hold F9 to talk)"
    Write-Host "  3) Wake word (say 'hey jarvis')"
    Write-Host "  4) Run offline tests"
    Write-Host "  5) Show latency summary"
    Write-Host "  6) Speed test: Gemini vs offline Ollama"
    switch (Read-Host "Pick 1-6") {
        "1" { $Mode = "text" }
        "2" { $Mode = "voice" }
        "3" { $Mode = "wake" }
        "4" { $Mode = "tests" }
        "5" { $Mode = "latency" }
        "6" { $Mode = "bench" }
        default { Write-Host "Not a valid choice."; exit 1 }
    }
}

if (-not $Mode) { $Mode = "wake" }  # no -Mode: listen for "hey jarvis"

if ($Mode -eq "hearme") {
    # your own voice: 30 sentences, recordings stay in data\hearme
    $more = @()
    if ($Again) { $more += "--again" }
    if ($Delete) { $more += "--delete" }
    & $py -m jarvis.testmode hearme @more
    exit $LASTEXITCODE
}

if ($Mode -eq "wakeword") {
    $ww = @()
    if ($Install) { $ww += @("--install", $Install) }
    if ($Soak -gt 0) { $ww += @("--soak", $Soak) }
    if ($Remove) { $ww += "--remove" }
    & $py -m jarvis.wakemodel @ww
    exit $LASTEXITCODE
}

if ($Mode -eq "words") {
    if ($Add) { & $py -m jarvis.words --add $Add } else { & $py -m jarvis.words }
    exit $LASTEXITCODE
}

if ($Mode -eq "selfcheck") {
    & $py -m jarvis.selfcheck
    exit $LASTEXITCODE
}

if ($Mode -eq "cleanlog") {
    & $py -m jarvis.cleanlog
    exit $LASTEXITCODE
}

if ($Mode -eq "chess-setup") {
    & $py -m jarvis.chess_setup
    exit $LASTEXITCODE
}

if ($Mode -eq "apps") {
    # Counts how many installed apps resolve by name; opens nothing and needs no key
    & $py -m jarvis.appcheck
    exit $LASTEXITCODE
}

if ($Mode -eq "realtest") {
    # 40 spoken requests through Gemini Live on your real apps, twice. About 20 minutes; do not touch the PC.
    # -Failed: one run of only the requests that failed last time
    $more = @()
    if ($Failed) { $more += "--failed" }
    if ($Unseen) { $more += "--unseen" }
    if ($Noise) { $more += "--noise" }
    & $py -m jarvis.testmode realtest @more
    exit $LASTEXITCODE
}

if ($Mode -eq "setup") {
    & $py -m jarvis.firstrun --again
    & $py -m jarvis.firstrun --offline-check
    exit $LASTEXITCODE
}

if ($Mode -eq "doctor") {
    & $py -m jarvis.doctor
    exit $LASTEXITCODE
}

if ($Mode -eq "tests") {
    & $py -m unittest discover tests -v
    exit $LASTEXITCODE
}

if ($Mode -eq "bench") {
    & $py -m jarvis.testmode bench
    exit $LASTEXITCODE
}

if ($Mode -eq "dashboard") {
    & $py -m jarvis.dashboard
    exit $LASTEXITCODE
}

if ($Mode -eq "browsertest") {
    # Practice pages served from this PC, own data folder: nothing real is sent. Needs no key with -Brain stub.
    & $py -m jarvis.testmode humantest --browser --brain $Brain
    exit $LASTEXITCODE
}

if ($Mode -eq "realcheck") {
    # Real model, real public websites, your key: ten look-up jobs and 40 conversation lines. Report in data\humantest\REALCHECK.md
    & $py -m jarvis.testmode humantest.realcheck
    exit $LASTEXITCODE
}

if ($Mode -eq "scorecard") {
    # The 10 points: PASS, FAIL or UNPROVEN, from made-up cases (fakes: nothing on this PC is touched) and your logs. Report in data\SCORECARD.md
    $sc = @()
    if ($Since) { $sc += @("--since", $Since) }
    if ($Seen) { $sc += @("--seen", $Seen) }
    & $py -m jarvis.scorecard @sc
    exit $LASTEXITCODE
}

if ($Mode -eq "humantest" -or $Mode -eq "roomtest") {
    # Own throw-away database and logs in data\humantest (delete the folder any time). Needs no key with -Brain stub.
    $ht = @($Mode, "--brain", $Brain, "--noise-minutes", $NoiseMinutes)
    if ($Quick) { $ht += "--quick" }
    if ($NoiseOnly) { $ht += "--noise-only" }
    & $py -m jarvis.testmode humantest @ht
    exit $LASTEXITCODE
}

if ($Mode -eq "pcbench") {
    # Moves the mouse, types and opens Notepad, Calculator, Paint, File Explorer and your browser by itself. Own throw-away logs in data\pcbench.
    $pb = @("--runs", $Runs)
    if ($Brain -eq "real" -or $Brain -eq "live") { $pb += @("--brain", $Brain) }
    if ($Only) { $pb += @("--only", $Only) }
    & $py -m jarvis.testmode pcbench @pb
    exit $LASTEXITCODE
}

if ($Mode -eq "daily30") {
    # The 30 everyday tasks, timed. Opens apps and browser tabs by itself. Result in data\daily30.md
    & $py -m jarvis.testmode daily30
    exit $LASTEXITCODE
}

if ($Mode -eq "offlinetest") {
    # The same with the network blocked for Jarvis (your Wi-Fi stays on). Result in data\offlinetest.md
    & $py -m jarvis.testmode daily30 --offline
    exit $LASTEXITCODE
}

if ($Mode -eq "offline40") {
    # 40 tasks with the network blocked for Jarvis, including wrong-fact traps. Result in data\offline40.md
    & $py -m jarvis.testmode offline40
    exit $LASTEXITCODE
}

if ($Mode -eq "encyclopedia") {
    # Offline Wikipedia (about 1 GB). Asks before downloading anything
    & $py -m jarvis.encyclopedia
    exit $LASTEXITCODE
}

if ($Mode -eq "modelbench") {
    # Compares qwen3.5:4b with llama3.2:3b on this PC. Asks before any download. Result in data\model-bench.md
    & $py -m jarvis.testmode modelbench
    exit $LASTEXITCODE
}

if ($Mode -eq "checkall") {
    & $py -m jarvis.testmode checkall
    exit $LASTEXITCODE
}
if ($Mode -eq "mic") {
    & $py -m jarvis.micpick
    exit $LASTEXITCODE
}
if ($Mode -eq "enrol") {
    # Teaches Jarvis your voice (8 sentences, about 2 minutes) so TV and other people are ignored. Needs the microphone.
    & $py -m jarvis.enrol
    exit $LASTEXITCODE
}

if ($Mode -eq "voices") {
    # Plays a short sample of each Gemini Live voice (needs the key and speakers). Does not change your voice.
    $vv = @()
    if ($Gender) { $vv += @("--gender", $Gender) }
    if ($Voice) { $vv += @("--voice", $Voice) }
    if ($Extended) { $vv += "--extended" }
    & $py -m jarvis.livevoices @vv
    exit $LASTEXITCODE
}

if ($Mode -eq "setvoice") {
    if (-not $Voice) { Write-Host "Say which one:  .\run.ps1 -Mode setvoice -Voice Kore" -ForegroundColor Yellow; exit 1 }
    & $py -m jarvis.livevoices --set $Voice
    exit $LASTEXITCODE
}

if ($Mode -eq "selftest") {
    # Needs the speaker and microphone of THIS pc; the offline model is optional (its scenario is skipped without it)
    & $py -m jarvis.testmode jarvis --selftest
    exit $LASTEXITCODE
}

# Modes that talk to Gemini need the key; --latency and --offline do not (Ollama is local).
if ($Mode -ne "latency" -and -not $Offline) {
    $hasKey = { (Test-Path ".env") -and (Select-String -Path ".env" -Pattern "^GEMINI_API_KEY=\S+" -Quiet) }
    if (-not (& $hasKey)) { & $py -m jarvis.firstrun }  # asks for what is missing
    if (-not (& $hasKey)) {
        Write-Host "GEMINI_API_KEY is empty, so Jarvis cannot start online. Run this again when you have a key, or add -Offline." -ForegroundColor Yellow
        exit 1
    }
}

$flags = @()
if ($Mode -eq "voice") { $flags += "--voice" }
if ($Mode -eq "wake") { $flags += "--wake" }
if ($Mode -eq "latency") { $flags += "--latency" }
if ($Mute) { $flags += "--mute" }
if ($New) { $flags += "--new" }
if ($Offline) { $flags += "--offline" }
if ($NoLive) { $flags += "--no-live" }
if ($BargeIn -and $NoBargeIn) { Write-Host "Pick one: -BargeIn or -NoBargeIn." -ForegroundColor Yellow; exit 1 }
if ($BargeIn) { $flags += "--barge-in" }
if ($NoBargeIn) { $flags += "--no-barge-in" }
if ($Backchannel) { $flags += "--backchannel" }
if ($Avatar) { $flags += "--avatar" }
if ($Dashboard) { $flags += "--dashboard" }

& $py -m jarvis @flags
